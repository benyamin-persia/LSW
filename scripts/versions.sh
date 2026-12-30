# shellcheck shell=sh disable=SC2034
# What LSW is built from.  Sourced by the other scripts.
top=$(cd "$(dirname "$0")/.." && pwd)
SRC=${LSW_SRC:-$top/src}		# checkouts
OBJ=${LSW_OBJ:-$top/build}		# everything generated
PREFIX=${LSW_ROOT:-/opt/lsw}		# where the result is installed
JOBS=${JOBS:-$(nproc)}

WINE_URL=https://github.com/ValveSoftware/wine.git
WINE_REV=957ac7cfa4f533fe995b3cccdddf9646b25f16f0		# proton_11.0

DXVK_URL=https://github.com/doitsujin/dxvk.git
DXVK_REV=83247ae03db742faee609d31619a86dcdbfe0a3e		# v3.2.1

VKD3D_URL=https://github.com/HansKristian-Work/vkd3d-proton.git
VKD3D_REV=16ff748bd71a8662ac993fdf66f79370357608c4		# v3.2

# NVIDIA's NVAPI on top of the two, which DLSS and Reflex need
NVAPI_URL=https://github.com/jp7677/dxvk-nvapi.git
NVAPI_REV=158df97a071dc8b9cdba6a8feceb5c90bc27bd6f		# v0.9.3

# the Kernel-Mode Driver Framework, 1.33
KMDF_URL=https://github.com/microsoft/Windows-Driver-Frameworks.git
KMDF_REV=b6191d9543441329154da32f7ab9bdd97228dd3c

# .NET and HTML support, in the versions this Wine expects
WINEHQ=https://dl.winehq.org/wine
MONO=wine-mono/11.3.0/wine-mono-11.3.0-x86.tar.xz
MONO_SHA=54a1b0111c3fe4b785eae688af94d27e64995707ad648b6fee8000381b80d298
GECKO32=wine-gecko/2.47.4/wine-gecko-2.47.4-x86.tar.xz
GECKO32_SHA=2cfc8d5c948602e21eff8a78613e1826f2d033df9672cace87fed56e8310afb6
GECKO64=wine-gecko/2.47.4/wine-gecko-2.47.4-x86_64.tar.xz
GECKO64_SHA=fd88fc7e537d058d7a8abf0c1ebc90c574892a466de86706a26d254710a82814

# Windows 10 has ICU, and .NET uses it.  Wine's icu.dll forwards to these DLLs,
# which are part of Proton.
PROTON_RAW=https://raw.githubusercontent.com/ValveSoftware/Proton/e78e12322b45bb31e95420a98d41e9aa13c2c07f
ICU32=icu/icu-6.8.2-x86.tar.xz
ICU32_SHA=baca946cfcd542ef6db86193660dfd65040673ce293ee46ad9442fdd3286b640
ICU64=icu/icu-6.8.2-x86_64.tar.xz
ICU64_SHA=5fc3a5cf3af42d96f11c59db3033401ebd9488a2807175dd1931c873ca9a3387

# free fonts with the metrics of Arial, Times New Roman and Courier New
LIBERATION=https://dev-www.libreoffice.org/src/liberation-fonts-ttf-2.1.5.tar.gz
LIBERATION_SHA=7191c669bf38899f73a2094ed00f7b800553364f90e2637010a69c0e268f25d0

# free icons at the code points of Segoe Fluent Icons and Segoe MDL2 Assets
ICONS_RAW=https://raw.githubusercontent.com/unoplatform/uno.fonts/4f0aaee9689ce64f88823eb8fe36305c2c0f4caf
ICONS=webfonts/Uno%20Fluent%20Icons/uno-fluentui-assets.ttf
ICONS_SHA=4b81f01d293bf23093c79f9c4588444dd97cde006220f8fc01488dd530c11006
ICONS_LICENSE_SHA=7afed34064d93afd447bb2ef72398f68789792e302b0792d1bcc3217b204f88e

# The certificates of all public certificate authorities, one file for each decade.
# It grows, so signing-roots.txt has a hash for every certificate that we take.
CCADB=https://ccadb.my.salesforce-sites.com/ccadb/AllCertificatePEMsCSVFormat
CCADB_DECADES="1990 2000 2010 2020"

# replaces Wine's copy of vkd3d, whose HLSL compiler is behind D3DCompile()
VKD3D_LIB=2.2
VKD3D_LIB_SHA=6f8cdbfc52e36eb74ab6aff42b1e958c3d9af912ab8f23d16d63711f2bab051b
