#!/bin/bash
# Run the Windows test programs through the kernel's PE handler: they are
# executed directly, like any other program.  As root, in a VM:
#
#   tests/qemu/run.sh -k <release> -- tests/win/run.sh [test...]
#
# LSW_PREFIX may point to a ready-made prefix, which saves minutes under
# emulation.  With STOCK=1 the module is loaded but Wine is told not to use it.
# COMMANDS='delete tree' runs only these parts of the test "commands".
top=$(cd "$(dirname "$0")/../.." && pwd)
bin=$top/build/win
export HOME=${HOME:-/root}
[ "$STOCK" ] && export LSW_DISABLE=1
status=0
. "$top/tests/desktop.sh"
xserver
load() {
	insmod "$top/build/module/$(uname -r)/kernel/lsw.ko" loader="$top/build/tools/lsw" "$@" || exit 1
	chmod 666 /dev/lsw
}
reload() {
	"$top/build/tools/lsw" kill > /dev/null 2>&1
	for i in $(seq 30); do
		rmmod lsw 2>/dev/null && break
		sleep 1
	done
	load "$@"
}
load

check() {	# name expected-status expected-output command...
	local name=$1 want=$2 text=$3 out rc start=$SECONDS
	shift 3
	out=$(timeout "${TIMEOUT:-300}" "$@" 2>&1 < <(echo hello))
	rc=$?
	out=${out//$'\r'/}
	if [ $rc = "$want" ] && [[ $out == *"$text"* ]]; then
		echo "PASS $name ($((SECONDS - start)) s)"
	else
		echo "FAIL $name (status $rc, expected $want, $((SECONDS - start)) s)"
		status=1
		echo "$out" | tail -n 60 | sed 's/^/     /'
		return
	fi
	[ "$VERBOSE" ] && echo "$out" | sed 's/^/     /'
}

# A prefix of another version is updated by the first program, which takes minutes under emulation.
timeout 1500 "$bin/args64.exe" > /dev/null 2>&1 < /dev/null

tests=${*:-exec console sync handles closing iocp sockets alpc winrt mui sideload container syscalls win7 fonts gesture d2d d2draw d2effect d2builtin d2custom d2list d2stroke uianim buffer dwm transparent display wic api times propsys listgroup tasks files projfs cloudfiles unixsock conpty firewall wfp callout protocol netfilter netconfig miniport netcx netmux connections streams wsk ddi ci signing audio ks driver services swdevice objsec registry regstore hkcr wdf umdf umdf1 wdfhid idd filter disks diskinfo stor scsi vdisk stdio toast msix hotkey inputfilter commands hardware d3d8 d3d9 d3d11 d3d12 vulkan dxgi duplication dcomp usb}
for t in $tests; do
	case $t in
	exec)
		cd "$bin" || exit 1
		for a in 64 32; do
			check "./args$a.exe" 42 $'arg1=[a b]\narg2=[c"d]\nstdin=[hello' ./args$a.exe 'a b' 'c"d'
			check "testdll$a.dll" 0 "dll $a-bit attached=1 args=[x y]" ./testdll$a.dll Entry x y
		done
		check "from PATH" 42 "64-bit" env PATH="$bin:$PATH" args64.exe
		check "environment" 0 '[%SHELL%] [/bin/sh] [%JAVA_HOME%] [C:\lib]' \
			env SHELL=/bin/sh JAVA_HOME=/usr/lib/jvm 'PYTHONPATH=C:\lib' "$top/build/tools/lsw" \
			cmd /c 'echo [%SHELL%] [%WINE_HOST_SHELL%] [%JAVA_HOME%] [%PYTHONPATH%]'
		check "environment of children" 0 '[%LC_CTYPE%] [C.UTF-8]' \
			env LC_CTYPE=C.UTF-8 "$top/build/tools/lsw" cmd /c 'cmd /c echo [%LC_CTYPE%] [%WINE_HOST_LC_CTYPE%]'
		;;
	hardware)
		# only for the virtual machine: this writes to devices
		[ "$QEMU" ] || continue
		for level in off sensors full; do
			reload hw=$level
			for a in 64 32; do
				check "driver$a hw=$level" 0 "0 failures" "$bin/driver$a.exe" --hardware $level
			done
		done
		reload
		;;
	syscalls)
		check syscalls64 0 "0 failures" "$bin/syscalls64.exe" ${STOCK:-int80}
		;;
	registry)
		check registry64 0 "0 failures" "$bin/registry64.exe"
		check registry32 0 "0 failures" "$bin/registry32.exe"
		check "registry32 with a 64-bit driver" 0 "0 failures" "$bin/registry32.exe" 64
		check "registry64 with a 32-bit driver" 0 "0 failures" "$bin/registry64.exe" 32
		;;
	regstore)
		# its memory that programs read, its files, and a server that is killed while they change
		for a in 64 32; do
			check regstore$a 0 "0 failures" "$bin/regstore$a.exe"
			check reghive$a 0 "0 failures" "$bin/reghive$a.exe"
			check offreg$a 0 "0 failures" "$bin/offreg$a.exe"
			check regnt$a 0 "0 failures" "$bin/regnt$a.exe"
			check regtx$a 0 "0 failures" "$bin/regtx$a.exe"
		done
		check regcrash 0 "regcrash: ok" env LSW="$top/build/tools/lsw" sh "$top/tests/regcrash.sh" "$bin/regcrash64.exe" 4
		;;
	hkcr)
		# what is registered for the user, in the registry, for COM and for the shell
		for a in 64 32; do
			check hkcr$a 0 "0 failures" "$bin/hkcr$a.exe"
		done
		;;
	wdf)
		# needs the driver framework, scripts/build-kmdf.sh
		[ -f "$bin/testwdf64.sys" ] || { echo "SKIP wdf"; continue; }
		for a in 64 32; do
			check wdf$a 0 "0 failures" "$bin/wdf$a.exe"
		done
		# as on 64-bit Windows, only 64-bit programs can install devices
		check wdfpnp64 0 "0 failures" "$bin/wdfpnp64.exe"
		TIMEOUT=${TIMEOUT:-1200} check drvinst64 0 "0 failures" "$bin/drvinst64.exe"
		check drvinst32 0 "0 failures" "$bin/drvinst32.exe"
		;;
	umdf)
		# needs the driver framework, too; this starts the 32-bit program itself
		[ -f "$bin/testumdf64.dll" ] || { echo "SKIP umdf"; continue; }
		check umdf64 0 "0 failures" "$bin/umdf64.exe"
		;;
	umdf1)
		# drivers for version 1 of UMDF, also above and below one for version 2; this starts the 32-bit program itself
		[ -f "$bin/testumdf164.dll" ] || { echo "SKIP umdf1"; continue; }
		check umdf164 0 "0 failures" "$bin/umdf164.exe"
		;;
	wdfhid)
		# HID minidrivers for both frameworks; this starts the 32-bit program itself
		[ -f "$bin/testhid64.dll" ] || { echo "SKIP wdfhid"; continue; }
		check wdfhid64 0 "0 failures" "$bin/wdfhid64.exe"
		;;
	idd)
		# a driver for displays, which needs Direct3D 11; this starts the 32-bit program itself
		[ -f "$bin/testidd64.dll" ] || { echo "SKIP idd"; continue; }
		check idd64 0 "0 failures" "$bin/idd64.exe"
		;;
	filter)
		# needs the filter manager of LSW's Wine
		[ -f "$bin/testflt64.sys" ] || { echo "SKIP filter"; continue; }
		TIMEOUT=${TIMEOUT:-1500} check filter64 0 "0 failures" "$bin/filter64.exe"
		TIMEOUT=${TIMEOUT:-1500} check filter32 0 "0 failures" "$bin/filter32.exe"
		TIMEOUT=${TIMEOUT:-1500} check "filter32 with a 64-bit driver" 0 "0 failures" "$bin/filter32.exe" 64
		TIMEOUT=${TIMEOUT:-1500} check "filter64 with a 32-bit driver" 0 "0 failures" "$bin/filter64.exe" 32
		;;
	callout)
		# drivers that look at packets, in a network of their own
		check "packet capture" 0 " 0 failures" python3 "$top/tests/net/capture.py"
		[ -f "$bin/testwfp64.sys" ] || { echo "SKIP callout"; continue; }
		for a in "64 64" "32 32" "32 64" "64 32"; do
			check "callout${a% *} with a ${a#* }-bit driver" 0 " 0 failures" python3 "$top/tests/net/callout.py" \
				"$top/build/tools/lsw" "$bin/callout${a% *}.exe" ${a#* }
		done
		;;
	protocol)
		# drivers that bind to network adapters, in a network of their own
		[ -f "$bin/testprot64.sys" ] || { echo "SKIP protocol"; continue; }
		for a in "64 64" "32 32" "32 64" "64 32"; do
			check "protocol${a% *} with a ${a#* }-bit driver" 0 " 0 failures" python3 "$top/tests/net/protocol.py" \
				"$top/build/tools/lsw" "$bin/protocol${a% *}.exe" ${a#* }
		done
		;;
	netfilter)
		# drivers between the network adapters and everything else, in the same way
		[ -f "$bin/testlwf64.sys" ] || { echo "SKIP netfilter"; continue; }
		for a in "64 64" "32 32" "32 64" "64 32"; do
			check "netfilter${a% *} with a ${a#* }-bit driver" 0 " 0 failures" python3 "$top/tests/net/protocol.py" \
				"$top/build/tools/lsw" "$bin/netfilter${a% *}.exe" ${a#* }
		done
		;;
	netconfig)
		# installing them from .inf files, and what is bound to what
		[ -f "$bin/testnotify64.dll" ] || { echo "SKIP netconfig"; continue; }
		for a in "64 64" "32 32" "32 64" "64 32"; do
			check "netconfig${a% *} with a ${a#* }-bit driver" 0 " 0 failures" python3 "$top/tests/net/protocol.py" \
				"$top/build/tools/lsw" "$bin/netconfig${a% *}.exe" ${a#* }
		done
		;;
	netcx)
		# adapters with a driver for the framework and NetAdapterCx
		[ -f "$bin/testnetcx64.sys" ] || { echo "SKIP netcx"; continue; }
		modprobe tun 2>/dev/null
		for a in "64 64" "32 32" "32 64" "64 32"; do
			check "netcx${a% *} with a ${a#* }-bit driver" 0 " 0 failures" python3 "$top/tests/net/protocol.py" \
				"$top/build/tools/lsw" "$bin/netcx${a% *}.exe" ${a#* }
		done
		;;
	miniport)
		# an adapter with a driver for NDIS 4, 5.0 and 5.1
		[ -f "$bin/testmini64.sys" ] || { echo "SKIP miniport"; continue; }
		modprobe tun 2>/dev/null
		for a in "64 64" "32 32" "32 64" "64 32"; do
			check "miniport${a% *} with a ${a#* }-bit driver" 0 " 0 failures" python3 "$top/tests/net/protocol.py" \
				"$top/build/tools/lsw" "$bin/miniport${a% *}.exe" ${a#* }
		done
		;;
	netmux)
		# a driver with two adapters of its own on top of another one, for NDIS 5 and NDIS 6
		[ -f "$bin/testmux64.sys" ] || { echo "SKIP netmux"; continue; }
		modprobe tun 2>/dev/null
		for a in "64 64" "32 32" "32 64" "64 32"; do
			check "netmux${a% *} with a ${a#* }-bit driver" 0 " 0 failures" python3 "$top/tests/net/protocol.py" \
				"$top/build/tools/lsw" "$bin/netmux${a% *}.exe" ${a#* }
		done
		;;
	connections)
		# drivers that decide about them
		[ -f "$bin/testale64.sys" ] || { echo "SKIP connections"; continue; }
		for a in "64 64" "32 32" "32 64" "64 32"; do
			check "connections${a% *} with a ${a#* }-bit driver" 0 " 0 failures" "$bin/connections${a% *}.exe" ${a#* }
		done
		;;
	streams)
		# drivers that read and change their data
		[ -f "$bin/teststm64.sys" ] || { echo "SKIP streams"; continue; }
		for a in "64 64" "32 32" "32 64" "64 32"; do
			check "streams${a% *} with a ${a#* }-bit driver" 0 " 0 failures" "$bin/streams${a% *}.exe" ${a#* }
		done
		;;
	wsk)
		# sockets of drivers
		[ -f "$bin/testwsk64.sys" ] || { echo "SKIP wsk"; continue; }
		for a in "64 64" "32 32" "32 64" "64 32"; do
			check "wsk${a% *} with a ${a#* }-bit driver" 0 " 0 failures" "$bin/wsk${a% *}.exe" ${a#* }
		done
		;;
	ddi)
		# functions of the kernel that drivers use
		[ -f "$bin/testddi64.sys" ] || { echo "SKIP ddi"; continue; }
		for a in "64 64" "32 32" "32 64" "64 32"; do
			check "ddi${a% *} with a ${a#* }-bit driver" 0 " 0 failures" "$bin/ddi${a% *}.exe" ${a#* }
		done
		;;
	ci)
		# signatures of files, checked by a driver
		[ -f "$bin/testci64.sys" ] || { echo "SKIP ci"; continue; }
		for a in "64 64" "32 32" "32 64" "64 32"; do
			check "ci${a% *} with a ${a#* }-bit driver" 0 " 0 failures" "$bin/ci${a% *}.exe" ${a#* }
		done
		;;
	ks)
		# a camera without hardware; the test runs the 32-bit program, too
		[ -f "$bin/testks64.sys" ] || { echo "SKIP ks"; continue; }
		for a in 64 32; do
			TIMEOUT=${TIMEOUT:-1500} check "ks with a $a-bit driver" 0 "ks (64-bit): " "$bin/ks64.exe" $a
		done
		;;
	audio)
		# virtual cables of a driver; the test runs the 32-bit program, too
		[ -f "$bin/testaudio64.sys" ] || { echo "SKIP audio"; continue; }
		for a in 64 32; do
			TIMEOUT=${TIMEOUT:-1500} check "audio with a $a-bit driver" 0 "audio (64-bit): " "$bin/audio64.exe" $a
		done
		;;
	stdio)
		# pipes of Linux as standard input and output
		for kind in pipes sockets; do
			for a in 64 32; do
				check "stdio$a with $kind" 0 " 0 failures" python3 "$top/tests/win/stdio.py" $kind "$bin/stdio$a.exe"
			done
		done
		;;
	transparent)
		# only a compositor shows what is behind a window; it ends at once if there is one already
		command -v xcompmgr > /dev/null || { echo "SKIP transparent, no xcompmgr"; continue; }
		xcompmgr -n > /dev/null 2>&1 &
		compositor=$!
		for a in 64 32; do
			TIMEOUT=${TIMEOUT:-1500} check transparent$a 0 " 0 failures" "$bin/transparent$a.exe"
		done
		kill $compositor 2> /dev/null
		;;
	toast)
		# notifications: with a program that plays the desktop's part, and in windows of their own
		[ -f "$bin/toast64.exe" ] || { echo "SKIP toast"; continue; }
		for a in 64 32; do
			check "toast$a with a notification service" 0 " 0 failures" dbus-run-session -- \
				sh -c '"$1/notifyd" & sleep 2; "$1/$2.exe" service; rc=$?; kill $!; exit $rc' sh "$bin" toast$a
			check "toast$a without one" 0 " 0 failures" env -u DBUS_SESSION_BUS_ADDRESS -u XDG_RUNTIME_DIR \
				"$bin/toast$a.exe" popup
		done
		;;
	msix)
		[ -f "$bin/msix64.exe" ] || { echo "SKIP msix"; continue; }
		for a in 64 32; do
			TIMEOUT=${TIMEOUT:-2400} check msix$a 0 " 0 failures" "$bin/msix$a.exe"
		done
		;;
	hotkey)
		# keys that are pressed while a program of Linux has the focus
		for tool in xdotool xev; do
			command -v $tool > /dev/null || { echo "SKIP hotkey, no $tool"; continue 2; }
		done
		for a in 64 32; do
			SLOW=${SLOW:-3} TIMEOUT=${TIMEOUT:-1500} check hotkey$a 0 " 0 failures" \
				python3 "$top/tests/win/hotkey.py" "$top/build/tools/lsw" "$bin/hotkey$a.exe"
		done
		;;
	inputfilter)
		# a driver between the keyboard, the mouse and the programs
		command -v xdotool > /dev/null || { echo "SKIP inputfilter, no xdotool"; continue; }
		for a in 64 32; do
			TIMEOUT=${TIMEOUT:-900} check inputfilter$a 0 " 0 failures" \
				python3 "$top/tests/win/inputfilter.py" "$top/build/tools/lsw" "$bin/inputfilter$a.exe"
		done
		;;
	commands)
		# command line programs of Windows, and what deleting does with links
		for t in ${COMMANDS:-choice more tree clip forfiles tzutil lists takeown waitfor sc xcopy powercfg robocopy volumes delete scripts cmd find findstr icacls setx certutil shutdown curl tar comp replace compact mountvol cmdkey system sfc query bitsadmin ping nslookup bcdedit wmic wmiscripts wmiobjects wmiperf wevtutil dism makecab where wsf netstat w32tm doskey subst tskill session help label mshta whoami runas accounts cipher eventcreate auditpol gpresult regini ftp nbtstat at volume_tools remote_tools sdbinst nltest perf wmievents diskpart diskimage mode powershell msiexec netsh_http winhttp wininet mail discs certificates pictures player dotnet automation upnp}; do
			TIMEOUT=2400 check "commands: $t" 0 " 0 failures" env LSW_TESTS="$bin" python3 "$top/tests/win/commands.py" "$top/build/tools/lsw" $t
		done
		;;
	usb)
		# with devices that a program plugs in over USB/IP, or a libusb that has nothing but them
		"$top/build/tools/lsw" kill
		usbenv=(LSW_USB_DEVICE="$top/build/tests/usb_device")
		if ! modprobe -q vhci-hcd; then
			[ -e "$top/build/tests/libusb-1.0.so.0" ] || { echo "SKIP usb, no vhci-hcd"; continue; }
			usbenv+=(LSW_USBIP="/tmp/lsw-usbip.$$" LD_PRELOAD="$top/build/tests/libusb-1.0.so.0")
		elif ! udevadm control --ping 2>/dev/null; then
			# Linux tells programs about new devices through udev
			mkdir -p /run/udev
			/lib/systemd/systemd-udevd --daemon --resolve-names=never || { echo "SKIP usb, no udevd"; continue; }
		fi
		for a in 64 32; do
			check usb$a 0 "0 failures" env "${usbenv[@]}" "$bin/usb$a.exe"
			check usbdrv$a 0 "0 failures" env "${usbenv[@]}" "$bin/usbdrv$a.exe"
		done
		[ -f "$bin/testumdf164.dll" ] && WINTEST=usb check umdf1usb 0 "0 failures" env "${usbenv[@]}" "$bin/umdf164.exe"
		"$top/build/tools/lsw" kill
		rm -f "/tmp/lsw-usbip.$$"
		;;
	projfs | cloudfiles)
		# the files have to be the same after a restart, when nobody remembers anything
		for a in 64 32; do
			opts=(-seed "${SEED:-1}" -ops "${OPS:-300}")
			TIMEOUT=${TIMEOUT:-900} check $t$a 0 "0 failures" "$bin/$t$a.exe" "${opts[@]}" -keep
			"$top/build/tools/lsw" kill
			check "$t$a after a restart" 0 "0 failures" "$bin/$t$a.exe" "${opts[@]}" -verify
			"$bin/$t$a.exe" -delete
		done
		;;
	tasks)
		# waits for many programs to start and end
		for a in 64 32; do
			TIMEOUT=${TIMEOUT:-1500} check $t$a 0 "0 failures" "$bin/$t$a.exe"
		done
		;;
	stor)
		# needs a build of the test drivers with LSW's Wine; the disks exist only in the memory of the driver
		[ -f "$bin/teststor64.sys" ] || { echo "SKIP stor"; continue; }
		for a in 64 32; do
			check stor$a 0 " 0 failures" "$bin/stor$a.exe"
			check "stor$a with extended requests" 0 " 0 failures" "$bin/stor$a.exe" extended
		done
		;;
	closing)
		# several processes with several threads, many times
		for a in 64 32; do
			TIMEOUT=${TIMEOUT:-900} check $t$a 0 "0 failures" "$bin/$t$a.exe"
		done
		;;
	scsi)
		# the same with the library for older drivers, and a CD drive
		[ -f "$bin/testscsi64.sys" ] || { echo "SKIP scsi"; continue; }
		for a in 64 32; do
			check scsi$a 0 " 0 failures" "$bin/scsi$a.exe"
		done
		;;
	vdisk)
		# disks in files that the test creates
		for a in 64 32; do
			TIMEOUT=${TIMEOUT:-900} check vdisk$a 0 " 0 failures" "$bin/vdisk$a.exe"
		done
		;;
	disks)
		# thousands of files on every file system
		for a in 64 32; do
			TIMEOUT=${TIMEOUT:-3000} check $t$a 0 " 0 failures" "$bin/$t$a.exe"
		done
		;;
	d2stroke)
		# slow in an emulated machine
		for a in 64 32; do
			FUZZ=${FUZZ:-30} TIMEOUT=${TIMEOUT:-1500} check $t$a 0 "0 failures" "$bin/$t$a.exe"
		done
		;;
	*)
		if [[ $t == d3d* || $t == dcomp || $t == api ]] && [ -z "$have_desktop" ]; then
			desktop
			have_desktop=1
		fi
		for a in 64 32; do
			check $t$a 0 "0 failures" "$bin/$t$a.exe"
		done
		;;
	esac
done
"$top/build/tools/lsw" kill
[ "$xvfb" ] && kill "$xvfb"
for i in $(seq 30); do
	sleep 1
	rmmod lsw 2>/dev/null && break
done
if [ -d /sys/module/lsw ]; then
	echo "FAIL rmmod"; status=1
	ls -l /proc/[0-9]*/fd 2>/dev/null | grep -E "^/proc|lsw" | grep -B1 -- "->" | head -20
	ps -eo pid,stat,wchan:30,args | grep -v "\]$" | tail -20
fi
exit $status
