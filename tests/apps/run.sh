#!/bin/bash
# Run well-known Windows programs, as their authors distribute them, through
# the kernel's PE handler.
#
#   tests/apps/run.sh fetch                               download them (590 MB)
#   tests/qemu/run.sh -k <release> -m 6G -t 3600 -- tests/apps/run.sh [test...]
#
# LSW_APPS is the download directory, build/apps by default.  LSW_PREFIX may
# point to a ready-made prefix.
top=$(cd "$(dirname "$0")/../.." && pwd)
here=$top/tests/apps
apps=${LSW_APPS:-$top/build/apps}

list="
78afa2a1c773caf3cf7edf62f857d2a8a5da55fb0fff5da416074c0d28b2b55f 7z64.exe https://github.com/ip7z/7zip/releases/download/25.01/7z2501-x64.exe
b96831eec5928384f0543d6b57c1f802952a0f2668e662882c0a785a2b52fb3b 7z32.exe https://github.com/ip7z/7zip/releases/download/25.01/7z2501.exe
8d3f33be9eb810f23c102f08475af2854e50484b8e4e06275e937be61ce3d2fb py312.zip https://www.python.org/ftp/python/3.12.8/python-3.12.8-embed-amd64.zip
760dc79bcb434ee80b1001a30bb6f798287881851bac6d8137867894d40ef1fc py38-32.zip https://www.python.org/ftp/python/3.8.10/python-3.8.10-embed-win32.zip
2b8f2256382f97ad51e29ff71f702961af466c4616393f767455501e6aece9b8 node.zip https://nodejs.org/dist/v22.12.0/node-v22.12.0-win-x64.zip
16c59ac9196b63afb872ce9b47f945b9821a3e1542ec125f16f6085a1c0f3c39 go.zip https://go.dev/dl/go1.23.4.windows-amd64.zip
8c7fffbf4eec1f43e63153cca6deb018e4360d4d6b0d99bbdd2a541c53b7fa1c sqlite.zip https://www.sqlite.org/2024/sqlite-tools-win-x64-3470200.zip
63e57c907ba20e3a29753810945b42528beff1c029c2f0723a2882458994ed8e npp.zip https://github.com/notepad-plus-plus/notepad-plus-plus/releases/download/v8.7.5/npp.8.7.5.portable.x64.zip
2f109b4bed56fa320c542f1d65eaddf1b2a01faa2a533654149ccf96b1eefa53 putty.exe https://the.earth.li/~sgtatham/putty/0.82/w32/putty.exe
d0f534024c42afd6cb4d38907c25cd2b249b79bbe6cc1dbee8e3e37c2b6e25a1 rg.zip https://github.com/BurntSushi/ripgrep/releases/download/14.1.1/ripgrep-14.1.1-x86_64-pc-windows-msvc.zip
64f467376f2ee364ba389461df4a29a8f8dd9aa38120d29046e70b9c82045d97 nuget.exe https://dist.nuget.org/win-x86-commandline/v6.12.2/nuget.exe
ed49ce5adb2162cc4a835d740486be729ba904627cca71fcb6c2b95be11b993d pwsh.zip https://github.com/PowerShell/PowerShell/releases/download/v7.4.6/PowerShell-7.4.6-win-x64.zip
bc9320fe54a376e7496c7effb4ea9b4f6f4cb8ee11fa9d2251b1f1a15cbaa1f2 WinRing0x64.gz https://raw.githubusercontent.com/LibreHardwareMonitor/LibreHardwareMonitor/v0.9.4/LibreHardwareMonitorLib/Resources/WinRing0x64.gz
b5fb3be37f1f0e8d3e717277bf6efb3ecdc28d13fb7c6ecb248a91f417c7141d WinRing0.gz https://raw.githubusercontent.com/LibreHardwareMonitor/LibreHardwareMonitor/v0.9.4/LibreHardwareMonitorLib/Resources/WinRing0.gz
89220a7865076b342892f98865f3499fb7c4cfd673159e89d352c360fd014c6a vigem.exe https://github.com/nefarius/ViGEmBus/releases/download/v1.22.0/ViGEmBus_1.22.0_x64_x86_arm64.exe
1f519a22e47187f70a1379a48ca604981c4fcf694f4e65b734aaa74a9fba3032 pawnio.exe https://github.com/namazso/PawnIO.Setup/releases/download/2.2.0/PawnIO_setup.exe
d260e038a592790fca010ca7e0aacfac8ab65adca3cc5880e8e817438b4c749c pawnio-modules.zip https://github.com/namazso/PawnIO.Modules/releases/download/0.2.3/release_0_2_3.zip
f4bbbcb82e6258641b887c74bc81c4c5f66e4aa811808dfc304347687b7605f6 hidhide.exe https://github.com/nefarius/HidHide/releases/download/v1.5.230.0/HidHide_1.5.230_x64.exe
cc0ff0eb1dc3f5188ae6300faef32bf5beeba4bdd6e8e445a9184072096b713b vcredist64.exe https://download.visualstudio.microsoft.com/download/pr/ced55bd0-7b56-4221-832d-ba87f2f40e8c/CC0FF0EB1DC3F5188AE6300FAEF32BF5BEEBA4BDD6E8E445A9184072096B713B/VC_redist.x64.exe
073a70e00f77423e34bed98b86e600def93393ba5822204fac57a29324db9f7a winfsp.msi https://github.com/winfsp/winfsp/releases/download/v2.1/winfsp-2.1.25156.msi
0cfc68791703c80f96c729ebd38b63187de53e19baa1c603a7059d6ea87c5f52 winfsp-tests.zip https://github.com/winfsp/winfsp/releases/download/v2.1/winfsp-tests-2.1.25156.zip
69ff8cb37bfec3a75921c85ffd1c6370b50a9ec4ecef2cf3a009d488dcbf5465 dokan.msi https://github.com/dokan-dev/dokany/releases/download/v2.3.1.1000/Dokan_x64.msi
0c09f2611660441084ce0df425c51c11e147e6447963c3690f97e0b25c55ed64 vcredist32.exe https://download.visualstudio.microsoft.com/download/pr/ced55bd0-7b56-4221-832d-ba87f2f40e8c/0C09F2611660441084CE0DF425C51C11E147E6447963C3690F97E0B25C55ED64/VC_redist.x86.exe
d2e397cc4d33d65c6493dff83b9335bc341a3af31caafceef83f717fdab37448 lhm.zip https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases/download/v0.9.4/LibreHardwareMonitor-net472.zip
9f2cb12d87761a5e0bbd69960507172223132cbbfc32737dc4ed9803ae971288 electron64.zip https://github.com/electron/electron/releases/download/v33.2.0/electron-v33.2.0-win32-x64.zip
2ccd1d40f84937cd71aa95993878fbeea3e3f24eddc29b9ee3d075c3d6fadd17 electron32.zip https://github.com/electron/electron/releases/download/v33.2.0/electron-v33.2.0-win32-ia32.zip
50b04b55425b5c465d076cdb184f63a0cd0f86f6ec8bb4d5860114a713d2c29a git.zip https://github.com/git-for-windows/git/releases/download/v2.47.1.windows.1/MinGit-2.47.1-64-bit.zip
36e2609b7ceefedcb978ce5c48caf9e0e5af83423717c4e2e3c1d7ebca8f62a5 tap.zip https://github.com/OpenVPN/tap-windows6/releases/download/9.27.0/dist.win10.zip
b9c29ae25b5af80fda0f67b54411d74bac686e84e9ac17f7b266ed9aa20f0e65 openvpn2010.exe https://swupdate.openvpn.net/community/releases/openvpn-2.1.4-install.exe
02e1013ee8d548edc3fbafab672977ea8c677cf1f0b57018652fcf2a2411cbfb tapwindows2013.exe https://swupdate.openvpn.net/community/releases/tap-windows-9.9.2_3.exe
19bca902826ef0dc9a6cf849297ce43ba8b2844bdb913c37230308d3274c953c openvpn26.msi https://swupdate.openvpn.net/community/releases/OpenVPN-2.6.14-I001-amd64.msi
77b20c83628280422ca04d8979ff61e5871592283231b258eec63afd1e8f3bc3 openvpn27.msi https://swupdate.openvpn.net/community/releases/OpenVPN-2.7.10-I001-amd64.msi
07c256185d6ee3652e09fa55c0b673e2624b565e02c4b9091c79ca7d2f24ef51 wintun.zip https://www.wintun.net/builds/wintun-0.14.1.zip
772c0b1463d8d2212716f43f06f4594d880dea4f735165bd68e388fc41b81605 wireguard.zip https://download.wireguard.com/wireguard-nt/wireguard-nt-0.10.1.zip
c7a1369cd73c8165be00c66e90291c4dd67784de7c3aa3af18c68ebedffa6ea9 openssh.zip https://github.com/PowerShell/Win32-OpenSSH/releases/download/v9.8.1.0p1-Preview/OpenSSH-Win64.zip
7bfed60ad61b785c914b38b61555a975488e1d3ec472dbfb2fcdf498fca75242 wireguard.msi https://download.wireguard.com/windows-client/wireguard-amd64-1.1.1.msi
6e5d4359865277430d4ae88c73fb7e648a0ed8e81aea5002478179cfcb0bb0e1 com0com.zip https://downloads.sourceforge.net/project/com0com/com0com/3.0.0.0/com0com-3.0.0.0-i386-and-x64-signed.zip
fa33e25f9a46c61e4e0cd83362c51c3d2a45c6fe4091aad7507e240e40f1a520 scream.zip https://github.com/duncanthrax/scream/releases/download/4.0/Scream4.0.zip
673b0ecc23634d85213ba46e309bfb788ac83fcc14e4976773b324592401303a winbtrfs.zip https://github.com/maharmstone/btrfs/releases/download/v1.9/btrfs-1.9.zip
3c127f8e70c6b056a0185850efb71b9c45d2ff493b7df6b7b648eb89ec84214d ext2fsd.exe https://github.com/bobranten/Ext4Fsd/releases/download/v0.71/Ext2Fsd-0.71-setup.exe
4221486a0d36ef96ab1ed2a537747388655c4c2e470911646f4102d0b88fbdc6 zttap300.sys https://raw.githubusercontent.com/zerotier/ZeroTierOne/1.14.2/ext/bin/tap-windows-ndis6/x64/zttap300.sys
c5f851ec236f8a304535c7b4dd063e841af6ce4d0bc17a73ef163e11ab04c442 zttap300.inf https://raw.githubusercontent.com/zerotier/ZeroTierOne/1.14.2/ext/bin/tap-windows-ndis6/x64/zttap300.inf
38c0bbbca2e32509a32150990dbebf98be4ffe2c141a23e878cbeb6c7d483365 zttap300.cat https://raw.githubusercontent.com/zerotier/ZeroTierOne/1.14.2/ext/bin/tap-windows-ndis6/x64/zttap300.cat
54e74a7906af47c2b07f0ea171973d6abb123549a1c66cf0cc6f24ec5e55a237 Neo6_x64_VPN.sys https://raw.githubusercontent.com/SoftEtherVPN/SoftEtherVPN/5.02.5187/src/bin/hamcore/DriverPackages/Neo6_Win10/x64/Neo6_x64_VPN.sys
8f049a53bab3f1a16f118c91c15569cceef4b2955905c8f7c70f7952f9c175b8 Neo6_x64_VPN.inf https://raw.githubusercontent.com/SoftEtherVPN/SoftEtherVPN/5.02.5187/src/bin/hamcore/DriverPackages/Neo6_Win10/x64/Neo6_x64_VPN.inf
162c56608532ef7c699520194fd2231550bab6d0a32c1bbb6866f22da8c45aed Neo6_x64_VPN.cat https://raw.githubusercontent.com/SoftEtherVPN/SoftEtherVPN/5.02.5187/src/bin/hamcore/DriverPackages/Neo6_Win10/x64/Neo6_x64_VPN.cat
"

if [ "$1" = fetch ]; then
	mkdir -p "$apps"
	while read -r sum name url; do
		[ "$url" ] || continue
		[ -f "$apps/$name" ] || curl -sSfL -o "$apps/$name" "$url" || exit 1
		echo "$sum  $apps/$name" | sha256sum -c - || exit 1
	done <<< "$list"
	exit
fi

export HOME=${HOME:-/root}
status=0
load() {
	insmod "$top/build/module/$(uname -r)/kernel/lsw.ko" loader="$top/build/tools/lsw" "$@" || exit 1
	chmod 666 /dev/lsw
}
load
ip link set lo up 2>/dev/null || ifconfig lo up 2>/dev/null || busybox ip link set lo up
. "$top/tests/desktop.sh"
xserver
work=$(mktemp -d)
cd "$work" || exit 1

check() {	# name expected-text command...
	local name=$1 text=$2 out rc start=$SECONDS
	shift 2
	out=$(timeout "${TIMEOUT:-900}" "$@" 2>&1 < /dev/null)
	rc=$?
	out=${out//$'\r'/}
	if [ $rc = 0 ] && [[ $out == *"$text"* ]]; then
		echo "PASS $name ($((SECONDS - start))s)"
		[ "$VERBOSE" ] && echo "$out" | tail -n 25 | sed 's/^/     /'
	else
		echo "FAIL $name (status $rc, $((SECONDS - start))s)"
		status=1
		echo "$out" | tail -n 40 | sed 's/^/     /'
		return 1
	fi
}

unpack() {
	mkdir -p "$1" && python3 -I -m zipfile -e "$apps/$1.zip" "$1"
	find "$1" -name '*.exe' -exec chmod +x {} +
}

# Files are on the work disk, which programs see as drive Z:.
win() { echo "Z:${1//\//\\}"; }

# install the runtime of Visual C++; the installer only says why it fails in its log
runtime() {
	check "Visual C++ runtime installer $1" "" "$2" /install /quiet /norestart ||
		grep -ah " e[0-9]*:\|Exit code\|rror 0x" "${LSW_PREFIX:-$HOME/.local/share/lsw/prefix}"/drive_c/users/*/AppData/Local/Temp/dd_vcredist*.log |
			tail -20 | cut -c1-200 | sed 's/^/     /'
}

screenshot() {	# name window-title seconds
	local i
	for ((i = 0; i < $3; i++)); do
		if xwininfo -root -tree 2>/dev/null | grep -q "$2"; then
			sleep 15
			[ "$LSW_OUT" ] && command -v xwd >/dev/null && xwd -root -silent > "$LSW_OUT/$1.xwd"
			echo "PASS $1 shows its window"
			return
		fi
		sleep 1
	done
	echo "FAIL $1: no window"
	status=1
}

for t in ${*:-7z sqlite rg python node go git dotnet pwsh gui electron winring0 pawnio vigem vcredist hidhide winfsp dokan tap openvpn openvpnmsi vlan wintun wireguard wireguardmsi openssh com0com scream winbtrfs ext2fsd}; do
	case $t in
	7z)
		for a in 64 32; do
			# the installer, then the program it installed
			cp "$apps/7z$a.exe" . && chmod +x "7z$a.exe"
			check "7-Zip $a-bit installer" "" "./7z$a.exe" /S "/D=$(win "$work/7zip$a")"
			chmod +x 7zip$a/*.exe
			check "7-Zip $a-bit compress" "Everything is Ok" "./7zip$a/7z.exe" a -mx3 -mmt4 "t$a.7z" "$(win "$top/kernel")" "$(win "$apps/sqlite.zip")"
			check "7-Zip $a-bit test" "Everything is Ok" "./7zip$a/7z.exe" t "t$a.7z"
		done
		;;
	sqlite)
		unpack sqlite
		check "SQLite" "333283335000" ./sqlite/sqlite3.exe t.db \
			"create table t(a); with recursive n(i) as (select 1 union all select i+1 from n where i<9999) insert into t select i from n; create index x on t(a); select sum(a*a) from t;"
		;;
	rg)
		unpack rg
		check "ripgrep" "obj_consume" ./rg/*/rg.exe -n obj_consume "$(win "$top/kernel")"
		;;
	python)
		unpack py312
		unpack py38-32
		cp "$here/check.py" .
		check "Python 3.12 64-bit" ": 0 failures" ./py312/python.exe check.py
		check "Python 3.8 32-bit" ": 0 failures" ./py38-32/python.exe check.py
		;;
	node)
		unpack node
		cp "$here/check.js" .
		check "Node.js 22" ": 0 failures" ./node/*/node.exe check.js
		;;
	go)
		unpack go
		cp "$here/main.go.txt" main.go
		export GOFLAGS=-mod=mod GOTOOLCHAIN=local GOCACHE GOTMPDIR
		GOCACHE=$(win "$work/gocache")
		check "Go 1.23 compiles" "" ./go/go/bin/go.exe build -o t.exe main.go
		chmod +x t.exe
		check "Go 1.23 program" "0 failures" ./t.exe
		;;
	git)
		# with a shell that needs Cygwin's fork()
		unpack git
		cp "$here/check.sh" .
		check "Git 2.47 and its shell" ": 0 failures" env WINEPATH="$(win "$work/git/cmd");$(win "$work/git/usr/bin")" \
			./git/usr/bin/sh.exe check.sh
		;;
	dotnet)
		# .NET Framework, that is wine-mono
		cp "$apps/nuget.exe" . && chmod +x nuget.exe
		check ".NET Framework 4 (NuGet)" "NuGet Version: 6.12.2" ./nuget.exe help
		;;
	pwsh)
		unpack pwsh
		export POWERSHELL_TELEMETRY_OPTOUT=1
		check ".NET 8 (PowerShell 7.4)" "sum=5050 Win32NT" ./pwsh/pwsh.exe -NoProfile -NonInteractive -Command \
			'$s = (1..100 | ForEach-Object -Parallel { $_ } -ThrottleLimit 4 | Measure-Object -Sum).Sum; "sum=$s $([Environment]::OSVersion.Platform)"'
		;;
	winring0)
		# a driver for hardware; "full" is only for the virtual machine
		for level in off sensors ${QEMU:+full}; do
			"$top/build/tools/lsw" kill
			sleep 2
			rmmod lsw && load hw=$level
			for a in x64:64 :32; do
				# there is a byte in front of the gzip header
				tail -c +2 "$apps/WinRing0${a%:*}.gz" | gunzip > "WinRing0${a%:*}.sys"
				check "WinRing0 ${a#*:}-bit hw=$level" ": " "$top/build/win/winring0${a#*:}.exe" \
					"WinRing0${a%:*}.sys" $level
			done
		done
		;;
	pawnio)
		# the driver of newer programs, with its installer; its modules are more interesting on a
		# machine from Intel with a bus for the memory modules, which QEMU also has:
		#   QEMU_ARGS="-M q35 -cpu max,smap=off,avx2=off,vendor=GenuineIntel,family=6,model=94,stepping=3"
		unpack pawnio-modules
		cp "$apps/pawnio.exe" . && chmod +x pawnio.exe
		check "PawnIO installer" "" ./pawnio.exe -install -silent
		for level in off sensors ${QEMU:+full}; do
			"$top/build/tools/lsw" kill
			sleep 2
			rmmod lsw && load hw=$level
			for a in 64 32; do
				check "PawnIO $a-bit hw=$level" ": " "$top/build/win/pawnio$a.exe" \
					"$(win "$work/pawnio-modules")" $level
			done
		done
		check "PawnIO uninstaller" "" ./pawnio.exe -uninstall -silent
		;;
	vigem)
		# a bus driver for virtual game controllers, with its installer
		cp "$apps/vigem.exe" . && chmod +x vigem.exe
		check "ViGEmBus installer" "" ./vigem.exe /exenoui /qn
		for a in 64 32; do
			check "ViGEmBus controllers $a-bit" ", 0 failures" "$top/build/win/vigem$a.exe"
		done
		;;
	vcredist)
		for a in 64 32; do
			cp "$apps/vcredist$a.exe" . && chmod +x "vcredist$a.exe"
			runtime "$a-bit" "./vcredist$a.exe"
		done
		;;
	hidhide)
		# a filter driver that hides game controllers from programs, seen with virtual ones
		# it would download the runtime
		cp "$apps"/{vcredist64,vigem,hidhide}.exe . && chmod +x vcredist64.exe vigem.exe hidhide.exe
		runtime "for HidHide" ./vcredist64.exe
		for i in vigem hidhide; do
			check "$i installer" "" ./$i.exe /exenoui /qn
		done
		# it wants a reboot
		"$top/build/tools/lsw" kill
		sleep 2
		for a in 64 32; do
			check "HidHide $a-bit" "HidHide hid them" "$top/build/win/vigem$a.exe"
		done
		;;
	winfsp)
		# a driver for file systems that are programs, with its installer and a file system in memory
		unpack winfsp-tests
		cp "$apps/winfsp.msi" .
		bin='C:\Program Files (x86)\WinFsp\bin'
		check "WinFsp installer" "" "$top/build/tools/lsw" msiexec /i "$(win "$work/winfsp.msi")" /qn INSTALLLEVEL=1000
		# (not directly: cmd /c removes the quotes of a path with parentheses if there are arguments)
		printf '@"%s\\memfs-x64.exe" -i -m X:\r\n' "$bin" > memfs.cmd
		"$top/build/tools/lsw" cmd /c memfs.cmd > /dev/null 2>&1 < /dev/null &
		for ((i = 0; i < 120; i++)); do
			"$top/build/tools/lsw" cmd /c 'if not exist X:\ exit 1' > /dev/null 2>&1 < /dev/null && break
			sleep 1
		done
		for a in 64 32; do
			check "WinFsp drive $a-bit" ", 0 failures" "$top/build/win/fsdrive$a.exe" X:
		done
		# its service starts the file system for the share
		check "WinFsp network drive" "is now connected" "$top/build/tools/lsw" net use Y: '\\memfs64\test'
		check "WinFsp network drive's name" '\\memfs64\test' "$top/build/tools/lsw" net use
		for d in Y: '\\memfs64\test'; do
			check "WinFsp share as $d" ", 0 failures" "$top/build/win/fsdrive64.exe" "$d"
		done
		check "WinFsp network drive disconnected" "deleted" "$top/build/tools/lsw" net use Y: /delete
		"$top/build/tools/lsw" cmd /c copy "$bin\winfsp-x*.dll" winfsp-tests > /dev/null 2>&1 < /dev/null
		for a in 64 32; do
			# some of them expect a program to start within three seconds, which an emulated machine doesn't manage
			check "WinFsp's own tests $a-bit" "COMPLETE" "./winfsp-tests/winfsp-tests-x${a/32/86}.exe" ${QEMU:+'-exec_*'}
		done
		"$top/build/tools/lsw" kill
		;;
	dokan)
		# the other widespread one: a file system in memory, one that shows a directory, and a network drive
		cp "$apps/dokan.msi" .
		check "Dokan installer" "" "$top/build/tools/lsw" msiexec /i "$(win "$work/dokan.msi")" /qn INSTALLLEVEL=1000
		drive=${LSW_PREFIX:-$HOME/.local/share/lsw/prefix}/drive_c
		dokan=$(echo "$drive/Program Files/Dokan/"DokanLibrary-*)
		mkdir -p "$drive/mirrored"
		for a in 64 32; do
			dir="$dokan$([ $a = 32 ] && echo /x86)/sample"
			for args in "memfs/memfs /l X:" "memfs/memfs /l X: /n \\myfs\\fs1" "mirror/mirror /r C:\\mirrored /l X:"; do
				set -- $args
				"$dir/$1.exe" "${@:2}" > fs.log 2>&1 < /dev/null &
				fs=$!
				for ((i = 0; i < 120; i++)); do
					"$top/build/tools/lsw" cmd /c 'if not exist X:\ exit 1' > /dev/null 2>&1 < /dev/null && break
					sleep 1
				done
				check "Dokan $a-bit $args" ", 0 failures" "$top/build/win/fsdrive$a.exe" X: || {
					kill -0 $fs 2> /dev/null && echo "     its process still runs" || {
						wait $fs
						echo "     its process has ended with status $?"
					}
					tail -n 20 fs.log | tr -d '\r' | sed 's/^/     its output: /'
				}
				"$dokan/dokanctl.exe" /u X: > /dev/null 2>&1 < /dev/null
				sleep 2
			done
		done
		"$top/build/tools/lsw" kill
		;;
	tap)
		# a driver for network adapters, that of OpenVPN; the test is the other end of the network
		unpack tap
		modprobe tun 2>/dev/null
		cd tap/dist.win10/amd64 || exit 1
		check "TAP driver installation" "Drivers installed successfully" ./devcon.exe install OemVista.inf 'root\tap0901'
		for a in 64 32; do
			check "TAP adapter $a-bit" ", 0 failures" "$top/build/win/tap$a.exe"
		done
		check "TAP driver restart" "1 device(s) restarted" ./devcon.exe restart 'root\tap0901'
		check "TAP adapter, again" ", 0 failures" "$top/build/win/tap64.exe"
		check "TAP driver removal" "1 device(s) were removed" ./devcon.exe remove 'root\tap0901'
		check "interface is gone" "" sh -c '! ls -d /sys/class/net/lsw*'
		cd "$work"
		;;
	openvpn)
		# with old drivers, for NDIS 5: one from 2013, and OpenVPN of 2010, which brings its own, with a tunnel
		cp "$apps/openvpn2010.exe" "$apps/tapwindows2013.exe" .
		chmod +x openvpn2010.exe tapwindows2013.exe
		modprobe tun 2>/dev/null
		check "TAP driver of 2013, setup" "" "$work/tapwindows2013.exe" /S
		for a in 64 32; do
			check "TAP adapter $a-bit" ", 0 failures" "$top/build/win/tap$a.exe"
		done
		check "OpenVPN 2.1.4 setup" "" "$work/openvpn2010.exe" /S
		for a in 64 32; do
			check "TAP adapter of 2010 $a-bit" ", 0 failures" "$top/build/win/tap$a.exe"
		done
		check "OpenVPN tunnel" "openvpn: 0 failures" python3 "$top/tests/net/openvpn.py" "$top/build/tools/lsw" \
			'C:\Program Files (x86)\OpenVPN\bin\openvpn.exe'
		# these continue in the background, as a copy of themselves
		drive=${LSW_PREFIX:-$HOME/.local/share/lsw/prefix}/drive_c
		check "OpenVPN 2.1.4 removal" "" "$drive/Program Files (x86)/OpenVPN/Uninstall.exe" /S
		check "TAP driver of 2013, removal" "" "$drive/Program Files/TAP-Windows/Uninstall.exe" /S
		check "adapters are gone" "gone" sh -c 'for i in $(seq 60); do
			"$0" reg query "HKLM\\System\\CurrentControlSet\\Enum\\Root\\NET" > /dev/null 2>&1 || { echo gone; exit; }; sleep 2; done' "$top/build/tools/lsw"
		;;
	openvpnmsi)
		# current ones, with drivers for TAP and data channel offload (and Wintun in 2.6), a service and a GUI
		cp "$apps/openvpn26.msi" "$apps/openvpn27.msi" .
		modprobe tun 2>/dev/null
		drive=${LSW_PREFIX:-$HOME/.local/share/lsw/prefix}/drive_c
		last=
		for v in 2.6 2.6 2.7; do
			msi=$(win "$work/openvpn2${v#2.}.msi")
			adapters="OpenVPN Data Channel Offload,OpenVPN TAP-Windows6,"
			[ $v != 2.6 ] || adapters=$adapters"OpenVPN Wintun,"
			check "OpenVPN $v setup" "" "$top/build/tools/lsw" msiexec /i "$msi" /qn
			check "adapters of OpenVPN" "$adapters" \
				sh -c '"$0" "$1" list | tr -d "\r" | cut -f 2 | sort | tr "\n" ,' \
				"$top/build/tools/lsw" "$drive/Program Files/OpenVPN/bin/tapctl.exe"
			if [ "$last" != $v ]; then
				for a in 64 32; do
					check "TAP adapter of OpenVPN $v $a-bit" ", 0 failures" "$top/build/win/tap$a.exe"
				done
				# needs OpenVPN for Linux as the other end
				if command -v openvpn > /dev/null; then
					check "OpenVPN $v with TLS, service and GUI" ", 0 failures" python3 "$top/tests/net/openvpn_tls.py" \
						"$top/build/tools/lsw" 'C:\Program Files\OpenVPN\bin' "$(command -v openvpn)"
				fi
			fi
			last=$v
			check "OpenVPN $v removal" "" "$top/build/tools/lsw" msiexec /x "$msi" /qn
			check "OpenVPN $v is gone" "gone" sh -c '"$0" reg query "HKLM\\System\\CurrentControlSet\\Enum\\Root\\NET" \
				> /dev/null 2>&1 || [ -e "$1" ] || echo gone' "$top/build/tools/lsw" "$drive/Program Files/OpenVPN/bin/openvpn.exe"
		done
		;;
	vlan)
		# the drivers of ZeroTier and SoftEther VPN, for networks over the internet that behave like a local one
		unpack tap
		modprobe tun 2>/dev/null
		cp -a "$apps"/zttap300.* "$apps"/Neo6_x64_VPN.* tap/dist.win10/amd64
		cd tap/dist.win10/amd64 || exit 1
		for d in 'ZeroTier zttap300.inf root\zttap300 zttap300' \
			 'SoftEther Neo6_x64_VPN.inf NeoAdapter_VPN NeoAdapter_VPN'; do
			set -- $d
			check "$1 driver installation" "Drivers installed successfully" ./devcon.exe install "$2" "$3"
			for a in 64 32; do
				check "$1 adapter $a-bit" ", 0 failures" "$top/build/win/tap$a.exe" "$4"
			done
			check "$1 driver removal" "1 device(s) were removed" ./devcon.exe remove "$3"
			check "interface is gone" "" sh -c '! ls -d /sys/class/net/lsw*'
		done
		cd "$work"
		;;
	wintun)
		# the network driver of WireGuard's authors, which many VPN clients have, through its library
		unpack wintun
		modprobe tun 2>/dev/null
		check "Wintun 64-bit" ", 0 failures" "$top/build/win/wintun64.exe" "$(win "$work/wintun/wintun/bin/amd64/wintun.dll")"
		check "Wintun 32-bit" ", 0 failures" "$top/build/win/wintun32.exe" "$(win "$work/wintun/wintun/bin/x86/wintun.dll")"
		check "interface is gone" "" sh -c '! ls -d /sys/class/net/lsw*'
		;;
	wireguard)
		# the driver that WireGuard for Windows uses, through its library, with an independent peer and that of Linux
		unpack wireguard
		modprobe tun 2>/dev/null
		for a in "64 amd64" "32 x86"; do
			for kernel in "" --kernel; do
				check "WireGuard ${a% *}-bit ${kernel:+with that of Linux}" ", 0 failures" \
					python3 "$top/tests/net/wireguard.py" $kernel "$top/build/tools/lsw" \
					"$top/build/win/wireguard${a% *}.exe" "$(win "$work/wireguard/wireguard-nt/bin/${a#* }/wireguard.dll")"
			done
		done
		;;
	wireguardmsi)
		# WireGuard for Windows itself, with a tunnel as a service and one from its window
		cp "$apps/wireguard.msi" .
		modprobe tun 2>/dev/null
		msi=$(win "$work/wireguard.msi")
		check "WireGuard setup" "" "$top/build/tools/lsw" msiexec /i "$msi" /qn DO_NOT_LAUNCH=1
		check "WireGuard for Windows" ", 0 failures" python3 "$top/tests/net/wireguard_app.py" \
			"$top/build/tools/lsw" 'C:\Program Files\WireGuard'
		check "WireGuard removal" "" "$top/build/tools/lsw" msiexec /x "$msi" /qn
		check "WireGuard is gone" "gone" sh -c '[ -e "$1" ] || "$0" sc query WireGuardManager > /dev/null || echo gone' \
			"$top/build/tools/lsw" "${LSW_PREFIX:-$HOME/.local/share/lsw/prefix}/drive_c/Program Files/WireGuard/wireguard.exe"
		;;
	openssh)
		# Microsoft's OpenSSH: its server as a service, to which its clients log on
		unpack openssh
		check "OpenSSH" ", 0 failures" python3 "$top/tests/apps/openssh.py" "$top/build/tools/lsw" "$work/openssh/OpenSSH-Win64"
		;;
	com0com)
		# pairs of serial ports that are connected with each other
		unpack com0com
		check "com0com installation" "" env CNC_INSTALL_COMX_COMX_PORTS=YES CNC_INSTALL_CNCA0_CNCB0_PORTS=YES \
			./com0com/Setup_com0com_v3.0.0.0_W7_x64_signed.exe /S
		dir='C:\Program Files (x86)\com0com'
		printf '@echo off\r\ncd /d "%s"\r\n"%s" %%*\r\n' "$dir" "$dir\setupc.exe" > setupc.bat
		printf '@echo off\r\n"%s" /S _?=%s\r\n' "$dir\uninstall.exe" "$dir" > uninstall.bat
		for a in 64 32; do
			check "serial ports $a-bit" ", 0 failures" "$top/build/win/serial$a.exe"
		done
		check "com0com, another pair" "CNCB2 PortName=COM21" "$top/build/tools/lsw" cmd /c setupc.bat \
			install 2 PortName=COM20 PortName=COM21
		check "mode" "Baud:            19200" "$top/build/tools/lsw" mode com20 19200,e,7,2
		check "com0com, removal of a pair" "Removed CNCB2" "$top/build/tools/lsw" cmd /c setupc.bat remove 2
		check "com0com removal" "" "$top/build/tools/lsw" cmd /c uninstall.bat
		check "ports are gone" "not currently available" sh -c '"$1" mode com21; true' - "$top/build/tools/lsw"
		;;
	scream)
		# a virtual sound card that sends what it plays to the network
		unpack scream
		"$top/build/tools/lsw" reg add 'HKLM\System\CurrentControlSet\Services\Scream\Options' \
			/v UnicastIPv4 /d 127.0.0.1 /f > /dev/null 2>&1
		for a in "64 x64" "32 x86"; do
			(
				cd "scream/Install/driver/${a#* }" || exit 1
				printf '@"%s" %%*\r\n' "$(win "$work/scream/Install/helpers/devcon-x64.exe")" > devcon.bat
				check "Scream ${a% *}-bit installation" "Drivers installed successfully" \
					"$top/build/tools/lsw" cmd /c devcon.bat install Scream.inf '*Scream'
				for b in 64 32; do
					check "sound of a $b-bit program" "scream: 0 failures" \
						python3 -I "$top/tests/apps/scream.py" 440 3 "$top/build/win/audio$b.exe" play Scream 440 3
				done
				check "Scream ${a% *}-bit removal" "removed" "$top/build/tools/lsw" cmd /c devcon.bat remove '*Scream'
				exit $status
			) || status=1
		done
		;;
	winbtrfs)
		# a file system driver for disks, on a RAM disk of our own driver
		unpack winbtrfs
		check "WinBtrfs installation" "" "$top/build/tools/lsw" rundll32.exe \
			setupapi.dll,InstallHinfSection DefaultInstall.NTamd64 132 "$(win "$work/winbtrfs/btrfs.inf")"
		"$top/build/tools/lsw" sc start btrfs > /dev/null 2>&1
		{
			printf '@echo off\r\n'
			printf '%%SystemRoot%%\\system32\\mkbtrfs.exe %%1 LSW || exit /b 1\r\nvol %%1\r\n'
			for b in 64 32; do
				printf '"%s" %%1\\ || exit /b 1\r\n' "$(win "$top/build/win/fsdrive$b.exe")"
			done
			printf 'xcopy "%s" %%1\\docs\\ /e /q || exit /b 1\r\n' "$(win "$top/docs")"
		} > btrfs.bat
		check "files on Btrfs" "disks (64-bit): " "$top/build/win/disks64.exe" 256 \
			--run "cmd /c $(win "$work/btrfs.bat") %1" --save "$(win "$work/btrfs.img")"
		# what does Linux say about it?
		if command -v btrfs > /dev/null; then
			check "Btrfs: check of the disk" "no error found" btrfs check btrfs.img
		fi
		mkdir -p btrfs.mnt
		if mount -t btrfs -o loop,ro btrfs.img btrfs.mnt 2>/dev/null; then
			check "Btrfs: files as Linux sees them" "" diff -r "$top/docs" btrfs.mnt/docs
			umount btrfs.mnt
		else
			echo "     this kernel has no Btrfs to compare with"
		fi
		rm -f btrfs.img
		;;
	ext2fsd)
		# the same with ext4, on a disk that Linux has made
		mkdir -p tree/links
		cp -r "$top/docs" tree/docs
		cp "$top/README.md" tree/links/file
		ln tree/links/file tree/links/hard
		ln -s ../docs/STATUS.md tree/links/soft
		mke2fs -q -t ext4 -L LSW -d tree ext4.img 200M || { echo "SKIP ext2fsd, no mke2fs"; continue; }
		mkdir -p tree/new && cp -r "$top/docs" tree/new/docs
		cp -a "$apps/ext2fsd.exe" . && chmod +x ext2fsd.exe
		# its installer asks a question if the service is there already
		"$top/build/tools/lsw" cmd /c "sc stop Ext2Srv & sc delete Ext2Srv" > /dev/null 2>&1
		check "Ext2Fsd installation" "" ./ext2fsd.exe /S
		"$top/build/tools/lsw" sc start Ext2Fsd > /dev/null 2>&1
		{
			printf '@echo off\r\nvol %%1\r\n'
			for b in 64 32; do
				# without those for things that this driver does in its own way: links, and what only reads
				printf '"%s" %%1\\ ' "$(win "$top/build/win/fsdrive$b.exe")"
				printf 'test_%s ' volume create overlapped rename sparse locks changes mapping mapping_changes security program threads
				printf '|| exit /b 1\r\n'
			done
			printf 'type %%1\\links\\soft > soft.txt || exit /b 1\r\n'
			printf 'xcopy %%1\\docs %%1\\new\\docs\\ /e /q || exit /b 1\r\n'
			printf 'ren %%1\\links\\hard harder || exit /b 1\r\n'
		} > ext4.bat
		mv tree/links/hard tree/links/harder
		check "files on ext4" "disks (64-bit): " "$top/build/win/disks64.exe" 200 --load "$(win "$work/ext4.img")" \
			--run "cmd /c $(win "$work/ext4.bat") %1" --save "$(win "$work/ext4.img")"
		check "ext4: a link made by Linux" "" cmp soft.txt "$top/docs/STATUS.md"
		check "ext4: check of the disk" "" e2fsck -fn ext4.img
		mkdir -p ext4.mnt
		if mount -t ext4 -o loop,ro ext4.img ext4.mnt 2>/dev/null; then
			check "ext4: files as Linux sees them" "" diff -r -x lost+found tree ext4.mnt
			umount ext4.mnt
		else
			echo "     this kernel has no ext4 to compare with"
		fi
		rm -f ext4.img
		;;
	electron)
		desktop
		for a in 64 32; do
			unpack electron$a
			check "Electron 33 $a-bit" ": 0 failures" ./electron$a/electron.exe --enable-logging "$(win "$here/electron")"
		done
		;;
	lhm)
		# reads the hardware with WinRing0, needs .NET Framework
		desktop
		unpack lhm
		./lhm/LibreHardwareMonitor.exe &
		screenshot LibreHardwareMonitor "Libre Hardware Monitor" 300
		;;
	gui)
		desktop
		unpack npp
		cp "$apps/putty.exe" . && chmod +x putty.exe
		./putty.exe &
		screenshot PuTTY "PuTTY" 120
		./npp/notepad++.exe "$(win "$top/README.md")" &
		screenshot Notepad++ "Notepad++" 300
		;;
	esac
done
"$top/build/tools/lsw" kill
sleep 1
[ "$xvfb" ] && kill "$xvfb"
rmmod lsw || { echo "FAIL rmmod"; status=1; }
exit $status
