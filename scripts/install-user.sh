#!/bin/sh
# Install Wine, DXVK, vkd3d-proton, dxvk-nvapi, the driver framework, the .NET and HTML
# packages and fonts to $LSW_ROOT (/opt/lsw).
set -e
. "$(dirname "$0")/versions.sh"
root=$DESTDIR$PREFIX

# The directory has to be ours alone, because uninstall.sh removes it.
marker=$root/.lsw-install
if [ ! -f "$marker" ] && [ -d "$root" ] && [ -n "$(ls -A "$root")" ]; then
	echo "$root exists and was not made by this script; set LSW_ROOT to another directory" >&2
	exit 1
fi
mkdir -p "$root"
cp "$top/VERSION" "$marker"

# STRIP=1 leaves the debugging information out
make -C "$OBJ/wine" install-lib DESTDIR="$DESTDIR" ${STRIP:+INSTALL_PROGRAM_FLAGS=-s} >/dev/null

# Network drivers need it to make their adapters.  Users in the group NET_GROUP
# can do so then, and with that change where the traffic of this machine goes.
# A new version is for the same group as the old one.
make -C "$top/tools" O="$OBJ/tools" LSW_ROOT="$PREFIX" "$OBJ/tools/lsw-net" >/dev/null
if [ -z "$NET_GROUP" ] && [ -n "$(getcap "$root/bin/lsw-net" 2>/dev/null)" ]; then
	NET_GROUP=$(stat -c %G "$root/bin/lsw-net")
fi
rm -f "$root/bin/lsw-net"
install -m 755 "$OBJ/tools/lsw-net" "$root/bin/lsw-net"
if [ -n "$NET_GROUP" ]; then
	chown "root:$NET_GROUP" "$root/bin/lsw-net"
	chmod 750 "$root/bin/lsw-net"
	setcap cap_net_admin,cap_net_raw,cap_bpf+ep "$root/bin/lsw-net"
fi

# only DLLs with this mark are looked up outside the prefix
builtin() {
	"$OBJ/wine/tools/winebuild/winebuild" --builtin "$1"
}

# next to Wine's own DLLs; the patched loader prefers these
for arch in x86_64 i386; do
	mkdir -p "$root/lib/wine/dxvk/$arch-windows"
	for f in "$OBJ/d3d/dxvk-$arch"/out/bin/*.dll "$OBJ/d3d/vkd3d-proton-$arch"/out/bin/*.dll; do
		[ -f "$f" ] || continue
		cp "$f" "$root/lib/wine/dxvk/$arch-windows/"
		builtin "$root/lib/wine/dxvk/$arch-windows/${f##*/}"
	done
done

# not like these, because only programs on machines with an NVIDIA card may find
# them: the lsw command makes links in the prefix
for arch in x86_64 i386; do
	mkdir -p "$root/lib/wine/nvapi/$arch-windows"
	for f in "$OBJ/d3d/dxvk-nvapi-$arch"/out/bin/*.dll; do
		[ ! -f "$f" ] || install -m 644 "$f" "$root/lib/wine/nvapi/$arch-windows/"
	done
done

# drivers find it like the ones that are part of Wine
for arch in x86_64 i386; do
	[ -f "$OBJ/kmdf/$arch/wdf01000.sys" ] || continue
	cp "$OBJ/kmdf/$arch/wdf01000.sys" "$root/lib/wine/$arch-windows/"
done

for p in "x86_64 ${ICU64##*/}" "i386 ${ICU32##*/}"; do
	dir=$root/lib/wine/${p% *}-windows
	[ -f "$SRC/dl/${p#* }" ] || continue
	for f in $(tar -tf "$SRC/dl/${p#* }"); do
		tar -xf "$SRC/dl/${p#* }" -C "$dir" --no-same-owner "$f"
		builtin "$dir/$f"
	done
done

# without these, programs that need .NET or show HTML do not run
unpack() {	# file directory
	[ -f "$SRC/dl/$1" ] || return 0
	mkdir -p "$root/share/wine/$2"
	tar -xf "$SRC/dl/$1" -C "$root/share/wine/$2" --no-same-owner
}
unpack "${MONO##*/}" mono
for d in "$root"/share/wine/mono/wine-mono-*; do	# only this version is used
	case ${MONO##*/} in "${d##*/}"-*) ;; *) [ ! -d "$d" ] || rm -r "$d" ;; esac
done
unpack "${GECKO32##*/}" gecko
unpack "${GECKO64##*/}" gecko

# without it, only the roots of the distribution vouch for signed programs, which are for web sites
if [ -f "$SRC/dl/signing-roots.sst" ]; then
	install -m 644 "$SRC/dl/signing-roots.sst" "$root/share/wine/"
	install -m 644 "$top/scripts/CDLA-Permissive-2.0.txt" "$root/share/wine/LICENSE.signing-roots"
fi

# Programs expect the fonts of Windows, and some open the files by name.  A
# prefix gets a copy of what is in this directory.
fonts() {	# Liberation font, name on Windows, files for regular, bold, italic and bold italic
	for p in "Regular:$3:Regular" "Bold:$4:Bold" "Italic:$5:Italic" "BoldItalic:$6:Bold Italic"; do
		style=${p##*:} from=${p%%:*} to=${p#*:} to=${to%%:*}
		[ -z "$to" ] || python3 -I "$top/scripts/rename-font.py" "$tmp/$1-$from.ttf" \
			"$root/share/wine/fonts/$to.ttf" "$2" "$style"
	done
}
if [ -f "$SRC/dl/${LIBERATION##*/}" ]; then
	tmp=$(mktemp -d)
	trap 'rm -rf "$tmp"' EXIT
	tar -xf "$SRC/dl/${LIBERATION##*/}" -C "$tmp" --no-same-owner --strip-components=1
	fonts LiberationSans "Arial" arial arialbd ariali arialbi
	fonts LiberationSans "Segoe UI" segoeui segoeuib segoeuii segoeuiz
	fonts LiberationSans "Microsoft Sans Serif" micross
	fonts LiberationSerif "Times New Roman" times timesbd timesi timesbi
	fonts LiberationMono "Courier New" cour courbd couri courbi
	fonts LiberationMono "Consolas" consola consolab consolai consolaz
	fonts LiberationMono "Lucida Console" lucon
	cp "$tmp/LICENSE" "$root/share/wine/fonts/LICENSE.liberation"
fi
if [ -f "$SRC/dl/${ICONS##*/}" ]; then
	icons() {	# name on Windows, file
		python3 -I "$top/scripts/rename-font.py" "$SRC/dl/${ICONS##*/}" "$root/share/wine/fonts/$2.ttf" "$1"
	}
	icons "Segoe Fluent Icons" SegoeIcons
	icons "Segoe MDL2 Assets" segmdl2
	cp "$SRC/dl/LICENSE.uno-fonts" "$root/share/wine/fonts/LICENSE.uno-fonts"
fi
