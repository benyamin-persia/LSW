#!/bin/sh
# Check out Proton's Wine, DXVK, vkd3d-proton, dxvk-nvapi and the driver framework at the
# versions LSW is tested with, and apply our patches.
set -e
force=$1
. "$(dirname "$0")/versions.sh"

checkout() {	# name url rev
	dir=$SRC/$1
	if [ ! -d "$dir/.git" ]; then
		git init -q "$dir"
		git -C "$dir" remote add origin "$2"
	fi
	git -C "$dir" cat-file -e "$3^{commit}" 2>/dev/null ||
		git -C "$dir" fetch -q --depth 1 origin "$3"
}

# .NET (wine-mono), HTML (wine-gecko) and Unicode (ICU) support, and fonts
fetch() {	# url sha256 [file]
	file=$SRC/dl/${3:-${1##*/}}
	[ -f "$file" ] || curl -fsSL -o "$file" "$1"
	echo "$2  $file" | sha256sum -c --quiet - || { rm -f "$file"; exit 1; }
}

mkdir -p "$SRC/dl"
if [ -z "$LSW_NO_ADDONS" ]; then
	fetch "$WINEHQ/$MONO" "$MONO_SHA"
	fetch "$WINEHQ/$GECKO32" "$GECKO32_SHA"
	fetch "$WINEHQ/$GECKO64" "$GECKO64_SHA"
	fetch "$PROTON_RAW/$ICU32" "$ICU32_SHA"
	fetch "$PROTON_RAW/$ICU64" "$ICU64_SHA"
	fetch "$LIBERATION" "$LIBERATION_SHA"
	fetch "$ICONS_RAW/$ICONS" "$ICONS_SHA"
	fetch "$ICONS_RAW/LICENSE.md" "$ICONS_LICENSE_SHA" LICENSE.uno-fonts

	# the roots that vouch for signed programs; nobody keeps old versions of this list,
	# so don't give up without it
	if [ ! "$SRC/dl/signing-roots.sst" -nt "$top/scripts/signing-roots.txt" ]; then
		tmp=$(mktemp -d)
		trap 'rm -rf "$tmp"' EXIT
		(for decade in $CCADB_DECADES; do
			curl -fsSL -o "$tmp/$decade.csv" "$CCADB?NotBeforeDecade=$decade" || exit 1
		done) && python3 -I "$top/scripts/signing-roots.py" build "$top/scripts/signing-roots.txt" \
			"$SRC/dl/signing-roots.sst" "$tmp"/*.csv ||
			echo "warning: no list of roots for signed programs, many will count as untrusted" >&2
		rm -r "$tmp"
	fi
fi
for p in "dxvk $DXVK_URL $DXVK_REV" "vkd3d-proton $VKD3D_URL $VKD3D_REV" "dxvk-nvapi $NVAPI_URL $NVAPI_REV"; do
	# shellcheck disable=SC2086
	set -- $p
	checkout "$@"
	dir=$SRC/$1 ours=$SRC/$1/.git/lsw.diff	# the patches that this script has applied
	if git -C "$dir" diff HEAD 2>/dev/null | cmp -s - "$ours" || git -C "$dir" diff --quiet HEAD 2>/dev/null ||
	   ! git -C "$dir" rev-parse -q --verify HEAD >/dev/null || [ "$force" = -f ]; then
		git -C "$dir" reset -q --hard	# also deletes the files that patches have added
		git -C "$dir" checkout -q -f "$3"
	else
		echo "$dir has local changes; use -f to discard them" >&2
		exit 1
	fi
	git -C "$dir" submodule update --init --recursive --depth 1
	for p in "$top/patches/$1"/*.patch; do
		[ -f "$p" ] || continue
		echo "applying ${p##*/}"
		git -C "$dir" apply --index "$p"
	done
	git -C "$dir" diff HEAD > "$ours"
done

checkout kmdf "$KMDF_URL" "$KMDF_REV"	# scripts/build-kmdf.sh makes a copy

checkout wine "$WINE_URL" "$WINE_REV"
cd "$SRC/wine"
# refs/lsw/fetched is what this script left behind the last time
if [ -n "$(git status --porcelain --untracked-files=no)" ] ||
   { git rev-parse -q --verify refs/heads/lsw >/dev/null &&
     [ "$(git rev-parse lsw)" != "$(git rev-parse -q --verify refs/lsw/fetched)" ]; }; then
	if [ "$force" != -f ]; then
		echo "$SRC/wine has local changes or commits; use -f to discard them" >&2
		exit 1
	fi
fi
git checkout -q -f -B lsw "$WINE_REV"
git -c user.name=lsw -c user.email=lsw@localhost am -q "$top"/patches/wine/*.patch
cmp include/wine/lsw.h "$top/include/uapi/lsw.h"
cmp include/wine/lsw_hw.h "$top/include/uapi/lsw_hw.h"
cmp include/wine/lsw_fast.h "$top/lib/lsw_fast.h"
"$top/scripts/update-vkd3d.sh" "$SRC/wine"
./autogen.sh	# files that Wine generates and Proton does not commit
git add -A
git -c user.name=lsw -c user.email=lsw@localhost commit -q -m "generated files"
git update-ref refs/lsw/fetched HEAD
