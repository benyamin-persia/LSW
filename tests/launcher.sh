#!/bin/bash
# Test what the lsw command passes on to Wine.  Needs neither the module nor
# Wine nor root.
#
#   tests/launcher.sh [path of the lsw command]
top=$(cd "$(dirname "$0")/.." && pwd)
lsw=$(realpath "${1:-$top/build/tools/lsw}") || exit 1
tmp=$(mktemp -d) || exit 1
trap 'rm -rf "$tmp"' EXIT
status=0

export HOME=$tmp/home LSW_ROOT=$tmp/root
unset LSW_PREFIX WINEPREFIX XDG_DATA_HOME WINEDLLOVERRIDES WINEDEBUG
unset PROTON_EAC_RUNTIME PROTON_BATTLEYE_RUNTIME LC_ALL LC_CTYPE LANG
mkdir -p "$HOME" "$LSW_ROOT/bin" "$LSW_ROOT/share/wine/mono" "$LSW_ROOT/share/wine/gecko"
# instead of Wine: show the arguments and what matters of the environment, but
# nothing else of it, which may be secret
cat > "$LSW_ROOT/bin/wine" <<'EOS'
#!/bin/sh
for a; do echo "arg=[$a]"; done
env | grep -E '^(WINE|PROTON_|LSW_|LC_|LD_LIBRARY_PATH|DXVK_|VKD3D_)'
EOS
chmod +x "$LSW_ROOT/bin/wine"

check() {	# name expected-line command...
	local name=$1 want=$2 out
	shift 2
	out=$("$@" 2>&1)
	if grep -qxF -- "$want" <<< "$out"; then
		echo "PASS $name"
	else
		echo "FAIL $name: no line \"$want\" in"
		sed 's/^/     /' <<< "$out"
		status=1
	fi
}
check_not() {	# name unwanted-pattern command...
	local name=$1 pattern=$2 out
	shift 2
	out=$("$@" 2>&1)
	if grep -q -- "$pattern" <<< "$out"; then
		echo "FAIL $name: \"$pattern\" in"
		sed 's/^/     /' <<< "$out"
		status=1
	else
		echo "PASS $name"
	fi
}

steam=$HOME/.local/share/Steam
library="$tmp/my games"
eac="$library/steamapps/common/Proton EasyAntiCheat Runtime"
be="$steam/steamapps/common/Proton BattlEye Runtime"

check "arguments" 'arg=[a "b" c]' "$lsw" --exe prog.exe 'a "b" c'
printf '@echo off\n' > "$tmp/script.CMD"
printf 'text\n' > "$tmp/readme.txt"
check "script" "arg=[$tmp/script.CMD]" "$lsw" "$tmp/script.CMD" "a b"
check "arguments of a script" "arg=[a b]" "$lsw" "$tmp/script.CMD" "a b"
check "something else" "lsw: $tmp/readme.txt is not a Windows program" "$lsw" "$tmp/readme.txt"
check "default prefix" "WINEPREFIX=$HOME/.local/share/lsw/prefix" "$lsw" wine x
check "chosen prefix" "WINEPREFIX=$tmp/p" env LSW_PREFIX="$tmp/p" "$lsw" wine x
check "UTF-8 in the C locale" "LC_CTYPE=C.UTF-8" "$lsw" wine x
check_not "no runtimes" PROTON_ "$lsw" wine x

mkdir -p "$steam/steamapps" "$eac" "$be/v1/lib64/wine"
printf '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n\t"1"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n}\n' \
	"$steam" "$library" > "$steam/steamapps/libraryfolders.vdf"
check_not "directory without the runtime" PROTON_EAC "$lsw" wine x
mkdir -p "$eac/v2/lib64"
check "EasyAntiCheat in another library" "PROTON_EAC_RUNTIME=$eac" "$lsw" wine x
check "BattlEye in the main library" "PROTON_BATTLEYE_RUNTIME=$be" "$lsw" wine x
check_not "switched off" "PROTON_EAC_RUNTIME=." env PROTON_EAC_RUNTIME= "$lsw" wine x
rm -rf "$eac"
mkdir -p "$HOME/.config/heroic/tools/runtimes/eac_runtime/v2/lib64"
check "EasyAntiCheat from Heroic" "PROTON_EAC_RUNTIME=$HOME/.config/heroic/tools/runtimes/eac_runtime" "$lsw" wine x
check "own overrides come last" \
	"WINEDLLOVERRIDES=beclient,beclient_x64=b,n;dotnetfx35.exe,dotnetfx35setup.exe=b;winebth.sys=d;d3d9=n" \
	env WINEDLLOVERRIDES=d3d9=n "$lsw" wine x

# NVIDIA's interface: for the test, a file is enough
nvapi=$LSW_ROOT/lib/wine/nvapi windows=$HOME/.local/share/lsw/prefix/drive_c/windows
check_not "nothing of NVIDIA without dxvk-nvapi" "DXVK_ENABLE_NVAPI\|nvapi" env LSW_NVAPI=1 "$lsw" wine x
mkdir -p "$nvapi/x86_64-windows" "$nvapi/i386-windows"
touch "$nvapi"/{x86_64-windows/nvapi64.dll,i386-windows/nvapi.dll}
check "NVAPI for every card" "DXVK_ENABLE_NVAPI=1" env LSW_NVAPI=1 "$lsw" wine x
check "NVAPI in a new prefix" "$nvapi/x86_64-windows/nvapi64.dll" readlink "$windows/system32/nvapi64.dll"
check "NVAPI for 32-bit programs" "$nvapi/i386-windows/nvapi.dll" readlink "$windows/syswow64/nvapi.dll"
check_not "NVAPI is for DXVK" "DXVK_ENABLE_NVAPI" env LSW_NVAPI=1 LSW_WINED3D=1 "$lsw" wine x
if [ ! -e /sys/module/nvidia ] && [ ! -e /sys/module/nouveau ] && [ ! -e /sys/module/nova_core ]; then
	check_not "no NVAPI without a card" "DXVK_ENABLE_NVAPI" "$lsw" wine x
	check_not "no link without a card" "nvapi" ls "$windows/system32"
fi
rm -f "$windows/system32/nvapi64.dll"
echo own > "$windows/system32/nvapi64.dll"
env LSW_NVAPI=1 "$lsw" wine x > /dev/null
"$lsw" wine x > /dev/null
check "somebody else's NVAPI stays" "own" cat "$windows/system32/nvapi64.dll"

# as a compatibility tool of Steam
data=$tmp/data game="$library/steamapps/common/A Game"
root=$LSW_ROOT
mkdir -p "$data" "$game" "$steam/legacycompat"
echo client > "$steam/legacycompat/steamclient64.dll"
mkdir -p "$HOME/.steam" && ln -s "$steam" "$HOME/.steam/root"
check "installs itself" "the properties of a game, under Compatibility." "$lsw" steam install
tool=$HOME/.steam/root/compatibilitytools.d/lsw
check "description of the tool" '      "to_oslist"    "linux"' cat "$tool/compatibilitytool.vdf"
export STEAM_COMPAT_DATA_PATH=$data STEAM_COMPAT_CLIENT_INSTALL_PATH=$steam
export STEAM_COMPAT_INSTALL_PATH=$game STEAM_COMPAT_LIBRARY_PATHS=$steam/steamapps:$library/steamapps
check "no bridge" "arg=[$game/g.exe]" "$tool/proton" run "$game/g.exe"
check_not "no steam.exe without a bridge" "steam.exe" "$tool/proton" run "$game/g.exe"

# an old and two new ones; those with the version of LSW's Wine are best
for v in 9.0-4 11.0-1 12.0-1; do
	p="$library/steamapps/common/Proton $v"
	mkdir -p "$p/files/lib/wine/x86_64-unix" "$p/files/lib/wine/x86_64-windows"
	echo "1700000000 proton-$v" > "$p/version"
	touch "$p"/files/lib/wine/x86_64-{unix/lsteamclient.so,windows/lsteamclient.dll,windows/steam.exe}
done
check "bridge" "bridge:   of $library/steamapps/common/Proton 11.0-1" "$lsw" steam
check "chosen bridge" "bridge:   of $p" env LSW_PROTON="$p" "$lsw" steam
printf '#!/bin/sh\necho "wineserver $1"\n' > "$root/bin/wineserver"
chmod +x "$root/bin/wineserver"
check "starts through steam.exe" 'arg=[C:\windows\system32\steam.exe]' "$tool/proton" waitforexitandrun "$game/g.exe" 'a b'
check "waits for others" "wineserver -w" "$tool/proton" waitforexitandrun "$game/g.exe"
check "arguments of a game" 'arg=[a b]' "$tool/proton" run "$game/g.exe" 'a b'
check "prefix of a game" "WINEPREFIX=$data/pfx" "$tool/proton" run "$game/g.exe"
check "directory for the bridge" "WINEDLLPATH=$data/lsw" "$tool/proton" run "$game/g.exe"
check "bridge is a link" "$library/steamapps/common/Proton 11.0-1/files/lib/wine/x86_64-unix/lsteamclient.so" \
	readlink "$data/lsw/x86_64-unix/lsteamclient.so"
check "drive of the library" "$library" readlink "$data/pfx/dosdevices/s:"
check "drives of a new prefix" "../drive_c" readlink "$data/pfx/dosdevices/c:"
check "client for Windows" "client" cat "$data/pfx/drive_c/Program Files (x86)/Steam/steamclient64.dll"
check "path for Windows" "arg=[-w]" "$tool/proton" getcompatpath /tmp
check "libraries of the system" "LD_LIBRARY_PATH=/sys" \
	env LD_LIBRARY_PATH=/runtime SYSTEM_LD_LIBRARY_PATH=/sys "$tool/proton" run "$game/g.exe"
check "locale of the system" "LC_ALL=C.UTF-8" env LC_ALL=C HOST_LC_ALL=C.UTF-8 "$tool/proton" run "$game/g.exe"
check "option of Steam" "WINE_HEAP_DELAY_FREE=1" \
	env STEAM_COMPAT_CONFIG=gamedrive,heapdelayfree "$tool/proton" run "$game/g.exe"
check "option of the user" "LSW_WINED3D=1" env PROTON_USE_WINED3D=1 "$tool/proton" run "$game/g.exe"
check "NVAPI for a known game" "DXVK_ENABLE_NVAPI=1" env SteamGameId=2395210 "$tool/proton" run "$game/g.exe"
check_not "NVAPI switched off by the user" "DXVK_ENABLE_NVAPI" \
	env SteamGameId=2395210 PROTON_FORCE_NVAPI=0 "$tool/proton" run "$game/g.exe"
check "arguments of Steam" 'arg=[-x,y]' \
	env 'STEAM_COMPAT_CONFIG=a,cmdlineappend:-x\,y,b' "$tool/proton" run "$game/g.exe"
check "option of a known game" "WINE_CPU_TOPOLOGY=16" env SteamGameId=19900 "$tool/proton" run "$game/g.exe"
check_not "not of another" "WINE_CPU_TOPOLOGY" env SteamGameId=1990 "$tool/proton" run "$game/g.exe"
check "BattlEye for a game of Steam" "PROTON_BATTLEYE_RUNTIME=$HOME/.steam/root/steamapps/common/${be##*/}" "$tool/proton" run "$game/g.exe"
exit $status
