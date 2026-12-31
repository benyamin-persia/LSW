# SPDX-License-Identifier: LGPL-2.1-or-later
# Windows test programs, cross-compiled for i386 and x86-64.
O ?= ../../build/win
CFLAGS = -O2 -Wall -Wno-format-zero-length -static-libgcc
CONSOLE = console driver sync handles closing iocp sockets alpc winrt mui container syscalls bench filebench args winring0 pawnio vigem registry regstore reghive offreg regnt regtx regcrash regbench hkcr win7 d3d8 d3d9 d3d11 d3d12 dxgi duplication dcomp transparent display d2d d2draw d2effect d2builtin d2custom d2list d2stroke fonts uianim buffer dwm wic api unixsock conpty usb objsec files fsdrive disks vdisk diskinfo propsys listgroup tasks tap swdevice wintun wireguard firewall serial stdio fileop sideload hotkey times services inputfilter usbdrv
# these use headers that C cannot
CPLUSPLUS = dcomp d2d d2draw d2effect d2builtin d2custom d2list d2stroke fonts uianim
TARGETS = $(foreach a,32 64,$(CONSOLE:%=$(O)/%$(a).exe) $(O)/testdll$(a).dll $(O)/testdrv$(a).sys $(O)/testreg$(a).sys $(O)/testslow$(a).sys $(O)/testdisk$(a).sys $(O)/testinput$(a).sys $(O)/testusb$(a).sys)

CC32 = i686-w64-mingw32-gcc
CC64 = x86_64-w64-mingw32-gcc
CXX32 = i686-w64-mingw32-g++
CXX64 = x86_64-w64-mingw32-g++
# drivers for the Kernel-Mode Driver Framework need its headers
KMDF ?= $(or $(LSW_OBJ),../../build)/kmdf
ifneq ($(wildcard $(KMDF)/x86_64/wdf01000.sys),)
WDFDRIVERS = testwdf testwdfpnp
CONSOLE += wdf wdfpnp drvinst
TARGETS += $(WDFDRIVERS:%=$(O)/%32.sys) $(WDFDRIVERS:%=$(O)/%64.sys)
endif
# and those for the User-Mode Driver Framework too
ifneq ($(wildcard $(KMDF)/src/publicinc/wdf/umdf),)
CONSOLE += umdf wdfhid idd
TARGETS += $(foreach d,testumdf testhid testidd,$(O)/$(d)32.dll $(O)/$(d)64.dll) $(O)/testhid32.sys $(O)/testhid64.sys
endif

# file system filters need the header and the libraries of the filter manager in LSW's Wine
WINESRC ?= $(or $(LSW_SRC),../../src)/proton-wine
WINEOBJ ?= $(or $(LSW_OBJ),../../build)/wine
FLTMGR = $(WINEOBJ)/dlls/fltmgr.sys/$(1)-windows/libfltmgr.a
FLTLIB = $(WINEOBJ)/dlls/fltlib/$(1)-windows/libfltlib.a
ifneq ($(and $(wildcard $(WINESRC)/include/ddk/fltkernel.h),$(wildcard $(WINEOBJ)/Makefile)),)
CONSOLE += filter
TARGETS += $(O)/testflt32.sys $(O)/testflt64.sys
endif

# Wine has the headers of Vulkan, mingw-w64 does not
ifneq ($(wildcard $(WINESRC)/include/wine/vulkan.h),)
CONSOLE += vulkan
TARGETS += $(foreach a,32 64,$(O)/vulkan$(a).exe)
endif

# mingw-w64 has no header for interaction contexts
ifneq ($(wildcard $(WINESRC)/include/interactioncontext.h),)
CONSOLE += gesture
TARGETS += $(foreach a,32 64,$(O)/gesture$(a).exe)
endif

# mingw-w64's headers for the Windows Filtering Platform lack the names of layers, conditions and flags
FWPHDRS = $(addprefix $(O)/include/,fwpmu.h fwpmtypes.h fwptypes.h iketypes.h ipsectypes.h)
ifneq ($(wildcard $(WINESRC)/include/fwpmtypes.h),)
CONSOLE += wfp
TARGETS += $(foreach a,32 64,$(O)/wfp$(a).exe)
endif

# mingw-w64 has no headers for projected file systems and cloud files
ifneq ($(wildcard $(WINESRC)/include/projectedfslib.h),)
CONSOLE += projfs
TARGETS += $(foreach a,32 64,$(O)/projfs$(a).exe)
endif
ifneq ($(wildcard $(WINESRC)/include/cfapi.h),)
CONSOLE += cloudfiles
TARGETS += $(foreach a,32 64,$(O)/cloudfiles$(a).exe)
endif

# drivers with callouts need headers and libraries that mingw-w64 doesn't have
FWPSHDRS = $(addprefix $(O)/include/,ndis.h fwpsk.h fwpmk.h)
WINELIB = $(WINEOBJ)/dlls/$(1).sys/$(2)-windows/lib$(1).a
NTOSLIB = $(WINEOBJ)/dlls/ntoskrnl.exe/$(1)-windows/libntoskrnl.a
ifneq ($(and $(wildcard $(WINESRC)/include/ddk/fwpsk.h),$(wildcard $(WINEOBJ)/Makefile)),)
CONSOLE += callout connections
TARGETS += $(foreach a,32 64,$(O)/callout$(a).exe $(O)/testwfp$(a).sys $(O)/connections$(a).exe $(O)/testale$(a).sys)
endif
# the data of connections
ifneq ($(and $(wildcard $(WINESRC)/dlls/fwpkclnt.sys/stream.c),$(wildcard $(WINEOBJ)/Makefile)),)
CONSOLE += streams
TARGETS += $(foreach a,32 64,$(O)/streams$(a).exe $(O)/teststm$(a).sys)
endif

# drivers that bind to network adapters
ifneq ($(and $(wildcard $(WINESRC)/dlls/ndis.sys/protocol.c),$(wildcard $(WINEOBJ)/Makefile)),)
CONSOLE += protocol
TARGETS += $(foreach a,32 64,$(O)/protocol$(a).exe $(O)/testprot$(a).sys)
endif
# drivers between them and the adapters
ifneq ($(and $(wildcard $(WINESRC)/dlls/ndis.sys/filter.c),$(wildcard $(WINEOBJ)/Makefile)),)
CONSOLE += netfilter
TARGETS += $(foreach a,32 64,$(O)/netfilter$(a).exe $(O)/testlwf$(a).sys)
endif
# adapters with drivers for NDIS 5 and before
ifneq ($(and $(wildcard $(WINESRC)/dlls/ndis.sys/miniport5.c),$(wildcard $(WINEOBJ)/Makefile)),)
CONSOLE += miniport
TARGETS += $(foreach a,32 64,$(O)/miniport$(a).exe $(O)/testmini$(a).sys)
endif
# and with drivers for the framework
ifneq ($(and $(WDFDRIVERS),$(wildcard $(WINESRC)/dlls/netadaptercx.sys/main.c),$(wildcard $(WINEOBJ)/Makefile)),)
CONSOLE += netcx
TARGETS += $(foreach a,32 64,$(O)/netcx$(a).exe $(O)/testnetcx$(a).sys)
endif
# drivers that are both a protocol and an adapter
ifneq ($(and $(wildcard $(WINESRC)/dlls/ndis.sys/intermediate.c),$(wildcard $(WINEOBJ)/Makefile)),)
CONSOLE += netmux
TARGETS += $(foreach a,32 64,$(O)/netmux$(a).exe $(O)/testmux$(a).sys)
endif
# and how both of them get installed
ifneq ($(and $(wildcard $(WINESRC)/dlls/netcfgx/bindings.c),$(wildcard $(WINEOBJ)/Makefile)),)
CONSOLE += netconfig
TARGETS += $(foreach a,32 64,$(O)/netconfig$(a).exe $(O)/testnotify$(a).dll $(O)/testpass$(a).sys)
endif

# the same with sockets
ifneq ($(and $(wildcard $(WINESRC)/dlls/netio.sys/unixlib.h),$(wildcard $(WINEOBJ)/Makefile)),)
CONSOLE += wsk
TARGETS += $(foreach a,32 64,$(O)/wsk$(a).exe $(O)/testwsk$(a).sys)
endif

# functions of the kernel, many of which mingw-w64 doesn't know
ifneq ($(and $(wildcard $(WINESRC)/include/ddk/netioddk.h),$(wildcard $(WINEOBJ)/Makefile)),)
CONSOLE += ddi
TARGETS += $(foreach a,32 64,$(O)/ddi$(a).exe $(O)/testddi$(a).sys)
endif

# drivers that check signatures
ifneq ($(and $(wildcard $(WINESRC)/dlls/ci/ci.spec),$(wildcard $(WINEOBJ)/Makefile)),)
CONSOLE += ci signing
TARGETS += $(foreach a,32 64,$(O)/ci$(a).exe $(O)/signing$(a).exe $(O)/testci$(a).sys) $(O)/ci/expected.txt
endif

# drivers of audio devices need a library that mingw-w64 has only the header of
ifneq ($(and $(wildcard $(WINESRC)/dlls/portcls.sys/port.c),$(wildcard $(WINEOBJ)/Makefile)),)
CONSOLE += audio
TARGETS += $(foreach a,32 64,$(O)/audio$(a).exe $(O)/testaudio$(a).sys)
endif

# packages of programs are described by the same kind of headers; the test makes its own packages
ifneq ($(and $(wildcard $(WINESRC)/dlls/appxpackaging/manifest.c),$(wildcard $(WINEOBJ)/Makefile)),)
CONSOLE += msix
TARGETS += $(foreach a,32 64,$(O)/msix$(a).exe) $(O)/msix/stamp
endif

# and those of cameras too
ifneq ($(and $(wildcard $(WINESRC)/dlls/ks.sys/pin.c),$(wildcard $(WINEOBJ)/Makefile)),)
CONSOLE += ks
TARGETS += $(foreach a,32 64,$(O)/ks$(a).exe $(O)/testks$(a).sys)
endif

# storage adapters, whose headers mingw has only in part
ifneq ($(and $(wildcard $(WINESRC)/dlls/storport.sys/queue.c),$(wildcard $(WINEOBJ)/Makefile)),)
CONSOLE += stor
TARGETS += $(foreach a,32 64,$(O)/stor$(a).exe $(O)/teststor$(a).sys $(O)/teststorx$(a).sys)
endif

# and older ones, for which it has only the import library
ifneq ($(and $(wildcard $(WINESRC)/dlls/scsiport.sys/scsiport.c),$(wildcard $(WINEOBJ)/Makefile)),)
CONSOLE += scsi
TARGETS += $(foreach a,32 64,$(O)/scsi$(a).exe $(O)/testscsi$(a).sys)
endif

# version 1 of UMDF, whose interfaces mingw-w64 doesn't have
ifneq ($(and $(wildcard $(WINESRC)/dlls/wudfx/device.c),$(wildcard $(WINEOBJ)/Makefile)),)
CONSOLE += umdf1
TARGETS += $(foreach a,32 64,$(O)/umdf1$(a).exe $(O)/testumdf1$(a).dll)
endif

# notifications need the headers that Wine's build makes
ifneq ($(and $(wildcard $(WINESRC)/dlls/wpnapps/toast.c),$(wildcard $(WINEOBJ)/Makefile)),)
CONSOLE += toast
TARGETS += $(foreach a,32 64,$(O)/toast$(a).exe)
ifeq ($(shell pkg-config --exists dbus-1 && echo yes),yes)
TARGETS += $(O)/notifyd
endif
endif

LIBS = -lole32 -luuid -lshell32 -lws2_32
umdf_LIBS = -lsetupapi -lnewdev -lcfgmgr32 -ladvapi32
umdf1_LIBS = $(umdf_LIBS) -lwinscard
wdfhid_LIBS = -lsetupapi -lnewdev -lhid -ladvapi32
msix_LIBS = -loleaut32 -lshlwapi -lcrypt32 -ladvapi32 -lruntimeobject
ks_LIBS = -lsetupapi -lnewdev -lksuser -lksguid -ladvapi32 -lstrmiids -lole32 -loleaut32 -luuid
idd_LIBS = -lsetupapi -lnewdev -ladvapi32 -lgdi32 -ldxguid
wdfpnp_LIBS = -lsetupapi -lnewdev -lcfgmgr32
drvinst_LIBS = -lsetupapi -lnewdev
miniport_LIBS = -lsetupapi -lnewdev -liphlpapi -lws2_32 -lole32
netcx_LIBS = $(miniport_LIBS)
driver_LIBS = -lntdll -lpsapi -lsetupapi
alpc_LIBS = -ladvapi32
services_LIBS = -lwtsapi32 -luserenv -ladvapi32 -lsetupapi -lnetapi32
winrt_LIBS = -loleaut32
container_LIBS = -ladvapi32
api_LIBS = -ladvapi32 -lgdi32 -lusp10
registry_LIBS = -lntdll
handles_LIBS = -lntdll -ladvapi32
closing_LIBS = -lntdll -ladvapi32 -lws2_32
regstore_LIBS = -lntdll
reghive_LIBS = -lntdll -ladvapi32
offreg_LIBS = -ladvapi32
regnt_LIBS = -lntdll -ladvapi32
regcrash_LIBS = -ladvapi32 -lktmw32
regtx_LIBS = -lntdll -ladvapi32 -lktmw32
hkcr_LIBS = -lntdll -ladvapi32 -loleaut32 -lshlwapi -lktmw32
vigem_LIBS = -lsetupapi -lhid -lxinput1_3 -ldinput8 -ldxguid
d3d9_LIBS = -ld3d9 -ld3d10 -ldxgi -ld3dcompiler_47
d3d11_LIBS = -ld3d11 -ldxgi -ld3dcompiler_47
d3d12_LIBS = -ld3d12 -ldxgi -ld3dcompiler_47
dxgi_LIBS = -lgdi32 -ld3d11 -ld3d12 -ldxgi -ldxguid
duplication_LIBS = -lgdi32 -ld3d11 -ldxgi -ldxguid
dcomp_LIBS = -ld3d11 -ld2d1 -ldxgi -ldcomp -lgdi32
propsys_LIBS = -loleaut32 -lpropsys
listgroup_LIBS = -lgdi32
d2d_LIBS = -ld2d1
d2draw_LIBS = -ld3d11 -ld2d1 -ldxgi
d2effect_LIBS = -ld3d11 -ld2d1 -ldxgi
d2builtin_LIBS = -ld3d11 -ld2d1 -ldxgi -lole32 -lwindowscodecs
d2custom_LIBS = -ld3d11 -ld2d1 -ldxgi -ld3dcompiler_47
d2list_LIBS = -ld3d11 -ld2d1 -ldxgi -ldwrite -lwindowscodecs -lgdi32
d2stroke_LIBS = -ld3d11 -ld2d1 -ldxgi
fonts_LIBS = -ldwrite -lgdi32 -ladvapi32
buffer_LIBS = -luxtheme -lgdi32
dwm_LIBS = -ldwmapi -lgdi32
transparent_LIBS = -ldwmapi -lgdi32 -ld3d9 -ld3d11 -ldxgi -lopengl32
wic_LIBS = -lwindowscodecs
usb_LIBS = -lsetupapi -lcfgmgr32 -lwinusb
usbdrv_LIBS = -lsetupapi -lcfgmgr32 -ladvapi32 -lwinusb
objsec_LIBS = -ladvapi32
files_LIBS = -municode -lpsapi
tasks_LIBS = -municode -loleaut32 -ladvapi32 -ltaskschd
tap_LIBS = -liphlpapi -lws2_32 -lole32 -ladvapi32
wintun_LIBS = -liphlpapi -lws2_32 -lole32
wireguard_LIBS = -liphlpapi -lws2_32 -lole32
firewall_LIBS = -lole32 -loleaut32 -luuid -ladvapi32 -lws2_32
wfp_LIBS = -lfwpuclnt -lws2_32 -lrpcrt4 -ladvapi32 -liphlpapi
sockets_LIBS = -lws2_32 -lmswsock
protocol_LIBS = -lws2_32 -ladvapi32 -liphlpapi
netmux_LIBS = -lws2_32 -ladvapi32 -liphlpapi -lsetupapi -lnewdev -lole32
netfilter_LIBS = -lws2_32 -ladvapi32 -liphlpapi
netconfig_LIBS = -lws2_32 -ladvapi32 -liphlpapi -lsetupapi -lole32
wsk_LIBS = -lws2_32 -ladvapi32 -liphlpapi
ci_LIBS = -lcrypt32 -lwintrust -ladvapi32
signing_LIBS = -lcrypt32 -lwintrust -ladvapi32
callout_LIBS = -lfwpuclnt -lws2_32 -lrpcrt4 -ladvapi32 -liphlpapi
connections_LIBS = -lfwpuclnt -lws2_32 -lrpcrt4 -ladvapi32 -luser32
streams_LIBS = -lfwpuclnt -lws2_32 -lmswsock -lrpcrt4 -ladvapi32
swdevice_LIBS = -lsetupapi -lcfgmgr32 -ladvapi32 -luser32
serial_LIBS = -lsetupapi -ladvapi32
stdio_LIBS = -lntdll
times_LIBS = -lntdll
audio_LIBS = -lsetupapi -lnewdev -lwinmm -lksuser -lksguid -ladvapi32
toast_LIBS = -lruntimeobject -ladvapi32
inputfilter_LIBS = -lsetupapi -ladvapi32 -lhid
disks_LIBS = -ladvapi32
stor_LIBS = -lsetupapi -lcfgmgr32 -lnewdev -ladvapi32
scsi_LIBS = -lsetupapi -lcfgmgr32 -lnewdev -ladvapi32
vdisk_LIBS = -lvirtdisk
diskinfo_LIBS = -lntdll -lsetupapi -lcfgmgr32
fsdrive_LIBS = -municode -ladvapi32 -lpsapi -lmpr

all: $(TARGETS)

$(O):
	mkdir -p $@

$(O)/win7%.exe: win7.c wintest.h | $(O)
	$(CC$*) $(CFLAGS) -Wl,--subsystem,console:6.1 -Wl,--major-os-version,6,--minor-os-version,1 -s -o $@ $< $(LIBS)

$(O)/testdll%.dll: testdll.c | $(O)
	$(CC$*) $(CFLAGS) -shared -s -o $@ $< -Wl,--kill-at -luuid

$(O)/testnotify%.dll: testnotify.c testnotify.h | $(O)
	$(CC$*) $(CFLAGS) -shared -s -o $@ $< -Wl,--kill-at -lole32 -luuid

# a kernel driver: no C runtime, imports from ntoskrnl.exe
DRVFLAGS = -Wno-multichar -D_WIN32_WINNT=0x0601 -DNTDDI_VERSION=0x06010000 \
	-shared -nostdlib -s -Wl,--subsystem,native -Wl,--image-base,0x10000 -Wl,--entry,
$(O)/testdrv32.sys: testdrv.c testdrv.h testhw.h | $(O)
	$(CC32) $(CFLAGS) -I/usr/i686-w64-mingw32/include/ddk $(DRVFLAGS)_DriverEntry@8 -o $@ $< -lntoskrnl -lhal -lgcc
$(O)/testdrv64.sys: testdrv.c testdrv.h testhw.h | $(O)
	$(CC64) $(CFLAGS) -I/usr/x86_64-w64-mingw32/include/ddk $(DRVFLAGS)DriverEntry -o $@ $< -lntoskrnl -lhal -lgcc

$(O)/testreg32.sys: testreg.c testreg.h | $(O)
	$(CC32) $(CFLAGS) -I/usr/i686-w64-mingw32/include/ddk $(DRVFLAGS)_DriverEntry@8 -o $@ $< -lntoskrnl -lhal -lgcc
$(O)/testreg64.sys: testreg.c testreg.h | $(O)
	$(CC64) $(CFLAGS) -I/usr/x86_64-w64-mingw32/include/ddk $(DRVFLAGS)DriverEntry -o $@ $< -lntoskrnl -lhal -lgcc

$(O)/testslow32.sys: testslow.c | $(O)
	$(CC32) $(CFLAGS) -I/usr/i686-w64-mingw32/include/ddk $(DRVFLAGS)_DriverEntry@8 -o $@ $< -lntoskrnl -lhal -lgcc
$(O)/testslow64.sys: testslow.c | $(O)
	$(CC64) $(CFLAGS) -I/usr/x86_64-w64-mingw32/include/ddk $(DRVFLAGS)DriverEntry -o $@ $< -lntoskrnl -lhal -lgcc

$(O)/testdisk32.sys: testdisk.c | $(O)
	$(CC32) $(CFLAGS) -I/usr/i686-w64-mingw32/include/ddk $(DRVFLAGS)_DriverEntry@8 -o $@ $< -lntoskrnl -lhal -lgcc
$(O)/testdisk64.sys: testdisk.c | $(O)
	$(CC64) $(CFLAGS) -I/usr/x86_64-w64-mingw32/include/ddk $(DRVFLAGS)DriverEntry -o $@ $< -lntoskrnl -lhal -lgcc

$(O)/testinput32.sys: testinput.c testinput.h | $(O)
	$(CC32) $(CFLAGS) -I/usr/i686-w64-mingw32/include/ddk $(DRVFLAGS)_DriverEntry@8 -o $@ $< -lntoskrnl -lhal -lgcc
$(O)/testinput64.sys: testinput.c testinput.h | $(O)
	$(CC64) $(CFLAGS) -I/usr/x86_64-w64-mingw32/include/ddk $(DRVFLAGS)DriverEntry -o $@ $< -lntoskrnl -lhal -lgcc

$(O)/testusb32.sys: testusb.c testusb.h | $(O)
	$(CC32) $(CFLAGS) -I/usr/i686-w64-mingw32/include/ddk $(DRVFLAGS)_DriverEntry@8 -o $@ $< -lusbd -lntoskrnl -lhal -lgcc
$(O)/testusb64.sys: testusb.c testusb.h | $(O)
	$(CC64) $(CFLAGS) -I/usr/x86_64-w64-mingw32/include/ddk $(DRVFLAGS)DriverEntry -o $@ $< -lusbd -lntoskrnl -lhal -lgcc

$(O)/driver32.exe $(O)/driver64.exe: testdrv.h
$(O)/disks32.exe $(O)/disks64.exe: packed.h
$(O)/inputfilter32.exe $(O)/inputfilter64.exe: testinput.h
$(O)/usbdrv32.exe $(O)/usbdrv64.exe: testusb.h
$(O)/registry32.exe $(O)/registry64.exe: testreg.h

# Wine's "make all" leaves out libraries that nothing in Wine uses
$(foreach a,i386 x86_64,$(call FLTMGR,$(a))): $(WINESRC)/dlls/fltmgr.sys/fltmgr.sys.spec
	$(MAKE) -C $(WINEOBJ) $(@:$(WINEOBJ)/%=%)
$(foreach a,i386 x86_64,$(call FLTLIB,$(a))): $(WINESRC)/dlls/fltlib/fltlib.spec
	$(MAKE) -C $(WINEOBJ) $(@:$(WINEOBJ)/%=%)

$(O)/include/fltkernel.h: $(WINESRC)/include/ddk/fltkernel.h
	mkdir -p $(@D)
	cp $< $@
FLTFLAGS = -Wno-unknown-pragmas -Wno-attributes -Wno-array-bounds -I$(O)/include
$(O)/testflt32.sys: testflt.c testflt.h $(O)/include/fltkernel.h $(call FLTMGR,i386)
	$(CC32) $(CFLAGS) $(FLTFLAGS) -I/usr/i686-w64-mingw32/include/ddk $(DRVFLAGS)_DriverEntry@8 -o $@ $< \
		$(call FLTMGR,i386) -lntoskrnl -lhal -lgcc
$(O)/testflt64.sys: testflt.c testflt.h $(O)/include/fltkernel.h $(call FLTMGR,x86_64)
	$(CC64) $(CFLAGS) $(FLTFLAGS) -I/usr/x86_64-w64-mingw32/include/ddk $(DRVFLAGS)DriverEntry -o $@ $< \
		$(call FLTMGR,x86_64) -lntoskrnl -lhal -lgcc

$(O)/filter32.exe $(O)/filter64.exe: testflt.h
$(O)/filter32.exe: $(call FLTLIB,i386)
$(O)/filter32.exe: filter_LIBS = $(call FLTLIB,i386) -lntdll
$(O)/filter64.exe: $(call FLTLIB,x86_64)
$(O)/filter64.exe: filter_LIBS = $(call FLTLIB,x86_64) -lntdll

$(O)/include/wine/vulkan.h: $(WINESRC)/include/wine/vulkan.h
	mkdir -p $(@D)
	cp $< $@
$(O)/vulkan32.exe $(O)/vulkan64.exe: $(O)/include/wine/vulkan.h
$(O)/vulkan32.exe $(O)/vulkan64.exe: CFLAGS += -I$(O)/include

$(O)/include/projectedfslib.h: $(WINESRC)/include/projectedfslib.h
	mkdir -p $(@D)
	cp $< $@
$(O)/projfs32.exe $(O)/projfs64.exe: $(O)/include/projectedfslib.h virttree.h
$(O)/projfs32.exe $(O)/projfs64.exe: CFLAGS += -I$(O)/include

$(O)/include/cfapi.h: $(WINESRC)/include/cfapi.h
	mkdir -p $(@D)
	cp $< $@
$(O)/cloudfiles32.exe $(O)/cloudfiles64.exe: $(O)/include/cfapi.h virttree.h
$(O)/cloudfiles32.exe $(O)/cloudfiles64.exe: CFLAGS += -I$(O)/include

$(O)/include/interactioncontext.h: $(WINESRC)/include/interactioncontext.h
	mkdir -p $(@D)
	cp $< $@
$(O)/gesture32.exe $(O)/gesture64.exe: $(O)/include/interactioncontext.h
$(O)/gesture32.exe $(O)/gesture64.exe: CFLAGS += -I$(O)/include

$(FWPHDRS): $(O)/include/%.h: $(WINESRC)/include/%.h
	mkdir -p $(@D)
	cp $< $@
$(O)/include/fwpstypes.h $(O)/include/ntddndis.h: $(O)/include/%.h: $(WINESRC)/include/%.h
	mkdir -p $(@D)
	cp $< $@
$(FWPSHDRS): $(O)/include/%.h: $(WINESRC)/include/ddk/%.h
	mkdir -p $(@D)
	cp $< $@
$(foreach p,wfp callout connections streams,$(O)/$(p)32.exe $(O)/$(p)64.exe): $(FWPHDRS) $(O)/include/fwpstypes.h
$(foreach p,wfp callout connections streams,$(O)/$(p)32.exe $(O)/$(p)64.exe): CFLAGS += -I$(O)/include
$(O)/callout32.exe $(O)/callout64.exe: testwfp.h
$(O)/connections32.exe $(O)/connections64.exe: testale.h
$(O)/streams32.exe $(O)/streams64.exe: teststm.h

$(foreach l,ndis fwpkclnt netio portcls ks storport scsiport hidparse usbd ksecdd cng,$(foreach a,i386 x86_64,$(call WINELIB,$(l),$(a)))) \
$(foreach a,i386 x86_64,$(call NTOSLIB,$(a))):
	$(MAKE) -C $(WINEOBJ) $(@:$(WINEOBJ)/%=%)
WFPLIBS = $(call WINELIB,fwpkclnt,$(1)) $(call WINELIB,ndis,$(1))
WFPDRV_DEPS = $(wildcard wfpcompat/*.h) $(FWPSHDRS) $(FWPHDRS) $(O)/include/fwpstypes.h $(O)/include/ntddndis.h
$(O)/testwfp32.sys $(O)/testwfp64.sys: testwfp.h
$(O)/testale32.sys $(O)/testale64.sys: testale.h
$(O)/teststm32.sys $(O)/teststm64.sys: teststm.h
$(O)/testwfp32.sys $(O)/testale32.sys $(O)/teststm32.sys: $(O)/%32.sys: %.c $(WFPDRV_DEPS) $(call WFPLIBS,i386)
	$(CC32) $(CFLAGS) -Iwfpcompat -I$(O)/include -I/usr/i686-w64-mingw32/include/ddk $(DRVFLAGS)_DriverEntry@8 -o $@ $< \
		$(call WFPLIBS,i386) -lntoskrnl -lhal -lgcc
$(O)/testwfp64.sys $(O)/testale64.sys $(O)/teststm64.sys: $(O)/%64.sys: %.c $(WFPDRV_DEPS) $(call WFPLIBS,x86_64)
	$(CC64) $(CFLAGS) -Iwfpcompat -I$(O)/include -I/usr/x86_64-w64-mingw32/include/ddk $(DRVFLAGS)DriverEntry -o $@ $< \
		$(call WFPLIBS,x86_64) -lntoskrnl -lhal -lgcc

$(O)/protocol32.exe $(O)/protocol64.exe: testprot.h farend.h
$(O)/netfilter32.exe $(O)/netfilter64.exe: testlwf.h testprot.h farend.h
$(O)/netconfig32.exe $(O)/netconfig64.exe: testlwf.h testpass.h testprot.h testnotify.h farend.h
$(O)/testprot32.sys $(O)/testprot64.sys: testprot.h
$(O)/testlwf32.sys $(O)/testlwf64.sys: testlwf.h
$(O)/miniport32.exe $(O)/miniport64.exe $(O)/testmini32.sys $(O)/testmini64.sys: testmini.h
$(O)/netcx32.exe $(O)/netcx64.exe $(O)/testnetcx32.sys $(O)/testnetcx64.sys: testnetcx.h testdrv.h
$(O)/miniport32.exe $(O)/miniport64.exe $(O)/netcx32.exe $(O)/netcx64.exe: adapter.h testlwf.h
$(O)/testmini32.sys $(O)/testmini64.sys $(O)/testnetcx32.sys $(O)/testnetcx64.sys: echonet.h
$(O)/testnetcx32.sys $(O)/testnetcx64.sys: netcxddi.h
$(O)/testnetcx32.sys: $(O)/libcng32.a
$(O)/testnetcx64.sys: $(O)/libcng64.a
$(O)/testnetcx32.sys $(O)/testnetcx64.sys: LIBCNG = $(filter %.a,$^)
$(O)/libcng32.a: cng.def | $(O)
	i686-w64-mingw32-dlltool -d $< -l $@
$(O)/libcng64.a: cng.def | $(O)
	x86_64-w64-mingw32-dlltool -d $< -l $@
$(O)/netmux32.exe $(O)/netmux64.exe: testmux.h testprot.h farend.h
$(O)/testmux32.sys $(O)/testmux64.sys: testmux.h
$(O)/testpass32.sys $(O)/testpass64.sys: testpass.h
NDISDRV_DEPS = wfpcompat/types.h $(O)/include/ndis.h $(O)/include/ntddndis.h
$(O)/testprot32.sys $(O)/testlwf32.sys $(O)/testmini32.sys $(O)/testmux32.sys $(O)/testpass32.sys: $(O)/%32.sys: %.c $(NDISDRV_DEPS) $(call WINELIB,ndis,i386)
	$(CC32) $(CFLAGS) -Iwfpcompat -I$(O)/include -I/usr/i686-w64-mingw32/include/ddk $(DRVFLAGS)_DriverEntry@8 -o $@ $< \
		$(call WINELIB,ndis,i386) -lntoskrnl -lhal -lgcc
$(O)/testprot64.sys $(O)/testlwf64.sys $(O)/testmini64.sys $(O)/testmux64.sys $(O)/testpass64.sys: $(O)/%64.sys: %.c $(NDISDRV_DEPS) $(call WINELIB,ndis,x86_64)
	$(CC64) $(CFLAGS) -Iwfpcompat -I$(O)/include -I/usr/x86_64-w64-mingw32/include/ddk $(DRVFLAGS)DriverEntry -o $@ $< \
		$(call WINELIB,ndis,x86_64) -lntoskrnl -lhal -lgcc

$(O)/include/wsk.h: $(O)/include/%.h: $(WINESRC)/include/ddk/%.h
	mkdir -p $(@D)
	cp $< $@
$(O)/wsk32.exe $(O)/wsk64.exe: testwsk.h $(O)/include/wsk.h
$(O)/wsk32.exe $(O)/wsk64.exe: CFLAGS += -I$(O)/include
TESTWSK_DEPS = testwsk.c testwsk.h $(wildcard wskcompat/*.h) $(O)/include/wsk.h
$(O)/testwsk32.sys: $(TESTWSK_DEPS) $(call WINELIB,netio,i386)
	$(CC32) $(CFLAGS) -Iwskcompat -I$(O)/include -I/usr/i686-w64-mingw32/include/ddk $(DRVFLAGS)_DriverEntry@8 -o $@ $< \
		$(call WINELIB,netio,i386) -lntoskrnl -lhal -lgcc
$(O)/testwsk64.sys: $(TESTWSK_DEPS) $(call WINELIB,netio,x86_64)
	$(CC64) $(CFLAGS) -Iwskcompat -I$(O)/include -I/usr/x86_64-w64-mingw32/include/ddk $(DRVFLAGS)DriverEntry -o $@ $< \
		$(call WINELIB,netio,x86_64) -lntoskrnl -lhal -lgcc

$(O)/include/netioddk.h $(O)/include/netiodef.h: $(O)/include/%.h:
	mkdir -p $(@D)
	cp $< $@
$(O)/include/netioddk.h: $(WINESRC)/include/ddk/netioddk.h
$(O)/include/netiodef.h: $(WINESRC)/include/netiodef.h
$(O)/ddi32.exe $(O)/ddi64.exe: testddi.h
TESTDDI_SRC = testddi.c ddidisk.c ddiio.c ddilib.c ddinmr.c ddirtl.c
TESTDDI_LIBS = $(foreach l,netio hidparse usbd storport ksecdd cng,$(call WINELIB,$(l),$(1))) $(call NTOSLIB,$(1))
TESTDDI_DEPS = $(TESTDDI_SRC) testddi.h $(wildcard wskcompat/*.h) $(addprefix $(O)/include/,wsk.h netioddk.h netiodef.h)
$(O)/testddi32.sys: $(TESTDDI_DEPS) $(call TESTDDI_LIBS,i386)
	$(CC32) $(CFLAGS) -Iwskcompat -I$(O)/include -I/usr/i686-w64-mingw32/include/ddk $(DRVFLAGS)_DriverEntry@8 -o $@ \
		$(TESTDDI_SRC) $(call TESTDDI_LIBS,i386) -lntoskrnl -lhal -lgcc
$(O)/testddi64.sys: $(TESTDDI_DEPS) $(call TESTDDI_LIBS,x86_64)
	$(CC64) $(CFLAGS) -Iwskcompat -I$(O)/include -I/usr/x86_64-w64-mingw32/include/ddk $(DRVFLAGS)DriverEntry -o $@ \
		$(TESTDDI_SRC) $(call TESTDDI_LIBS,x86_64) -lntoskrnl -lhal -lgcc

$(O)/ci32.exe $(O)/ci64.exe: testci.h
CILIB = $(WINEOBJ)/dlls/ci/$(1)-windows/libci.a
$(foreach a,i386 x86_64,$(call CILIB,$(a))):
	$(MAKE) -C $(WINEOBJ) $(@:$(WINEOBJ)/%=%)
$(O)/testci32.sys: testci.c testci.h $(call CILIB,i386) | $(O)
	$(CC32) $(CFLAGS) -I/usr/i686-w64-mingw32/include/ddk $(DRVFLAGS)_DriverEntry@8 -o $@ $< $(call CILIB,i386) -lntoskrnl -lhal -lgcc
$(O)/testci64.sys: testci.c testci.h $(call CILIB,x86_64) | $(O)
	$(CC64) $(CFLAGS) -I/usr/x86_64-w64-mingw32/include/ddk $(DRVFLAGS)DriverEntry -o $@ $< $(call CILIB,x86_64) -lntoskrnl -lhal -lgcc
$(O)/ci/expected.txt: cifiles.py msix.py ../../scripts/signing-roots.py $(O)/args64.exe
	python3 cifiles.py $(O)/args64.exe $(@D)

$(O)/stor32.exe $(O)/stor64.exe: teststor.h isoimage.h
$(O)/vdisk32.exe $(O)/vdisk64.exe: isoimage.h
$(O)/include/ddk/storport.h: $(WINESRC)/include/ddk/storport.h
	mkdir -p $(@D)
	cp $< $@
STORFLAGS = -DWINAPIV=__cdecl -I$(O)/include
$(O)/teststorx32.sys $(O)/teststorx64.sys: STORFLAGS += -DEXTENDED_REQUESTS=1
$(O)/teststor32.sys $(O)/teststorx32.sys: teststor.c teststor.h $(O)/include/ddk/storport.h $(call WINELIB,storport,i386) | $(O)
	$(CC32) $(CFLAGS) $(STORFLAGS) -I/usr/i686-w64-mingw32/include/ddk $(DRVFLAGS)_DriverEntry@8 -o $@ $< \
		$(call WINELIB,storport,i386) -lntoskrnl -lhal -lgcc
$(O)/teststor64.sys $(O)/teststorx64.sys: teststor.c teststor.h $(O)/include/ddk/storport.h $(call WINELIB,storport,x86_64) | $(O)
	$(CC64) $(CFLAGS) $(STORFLAGS) -I/usr/x86_64-w64-mingw32/include/ddk $(DRVFLAGS)DriverEntry -o $@ $< \
		$(call WINELIB,storport,x86_64) -lntoskrnl -lhal -lgcc

$(O)/scsi32.exe $(O)/scsi64.exe: testscsi.h isoimage.h
$(O)/testscsi32.sys: testscsi.c testscsi.h $(call WINELIB,scsiport,i386) | $(O)
	$(CC32) $(CFLAGS) -I/usr/i686-w64-mingw32/include/ddk $(DRVFLAGS)_DriverEntry@8 -o $@ $< \
		$(call WINELIB,scsiport,i386) -lntoskrnl -lhal -lgcc
$(O)/testscsi64.sys: testscsi.c testscsi.h $(call WINELIB,scsiport,x86_64) | $(O)
	$(CC64) $(CFLAGS) -I/usr/x86_64-w64-mingw32/include/ddk $(DRVFLAGS)DriverEntry -o $@ $< \
		$(call WINELIB,scsiport,x86_64) -lntoskrnl -lhal -lgcc

$(O)/audio32.exe $(O)/audio64.exe: testaudio.h
# it is in C++, like most drivers of this kind
AUDIOFLAGS = -Wno-unknown-pragmas -Wno-attributes -fno-exceptions -fno-rtti -fno-threadsafe-statics
$(O)/testaudio32.sys: testaudio.cpp testaudio.h $(call WINELIB,portcls,i386) | $(O)
	$(CXX32) $(CFLAGS) $(AUDIOFLAGS) -I/usr/i686-w64-mingw32/include/ddk $(DRVFLAGS)_DriverEntry@8 -o $@ $< \
		$(call WINELIB,portcls,i386) -lksguid -lntoskrnl -lhal -lgcc
$(O)/testaudio64.sys: testaudio.cpp testaudio.h $(call WINELIB,portcls,x86_64) | $(O)
	$(CXX64) $(CFLAGS) $(AUDIOFLAGS) -I/usr/x86_64-w64-mingw32/include/ddk $(DRVFLAGS)DriverEntry -o $@ $< \
		$(call WINELIB,portcls,x86_64) -lksguid -lntoskrnl -lhal -lgcc

$(O)/ks32.exe $(O)/ks64.exe: testks.h
KSFLAGS = -Wno-unknown-pragmas -Wno-attributes -Wno-missing-braces -DNOBITMAP
$(O)/testks32.sys: testks.c testks.h $(call WINELIB,ks,i386) | $(O)
	$(CC32) $(CFLAGS) $(KSFLAGS) -I/usr/i686-w64-mingw32/include/ddk $(DRVFLAGS)_DriverEntry@8 -o $@ $< \
		$(call WINELIB,ks,i386) -lksguid -lntoskrnl -lhal -lgcc
$(O)/testks64.sys: testks.c testks.h $(call WINELIB,ks,x86_64) | $(O)
	$(CC64) $(CFLAGS) $(KSFLAGS) -I/usr/x86_64-w64-mingw32/include/ddk $(DRVFLAGS)DriverEntry -o $@ $< \
		$(call WINELIB,ks,x86_64) -lksguid -lntoskrnl -lhal -lgcc

# mingw-w64 has no headers for notifications, and its other headers of the Windows Runtime are older
$(O)/include/winrt/stamp: $(WINEOBJ)/include/windows.ui.notifications.h
	mkdir -p $(@D)
	cp $(WINEOBJ)/include/windows.*.h $(WINEOBJ)/include/notificationactivationcallback.h $(@D)
	touch $@
$(O)/toast32.exe $(O)/toast64.exe: $(O)/include/winrt/stamp
$(O)/toast32.exe $(O)/toast64.exe: CFLAGS += -I$(O)/include/winrt

$(O)/msix32.exe $(O)/msix64.exe: $(O)/include/winrt/stamp $(O)/include/msix/appxpackaging.h
$(O)/msix32.exe $(O)/msix64.exe: CFLAGS += -I$(O)/include/winrt -I$(O)/include/msix -Wno-misleading-indentation
$(O)/include/msix/appxpackaging.h: $(WINEOBJ)/include/appxpackaging.h | $(O)
	mkdir -p $(@D)
	cp $< $@

# what is in the packages, and the packages themselves with certificates of their own
$(O)/msixapp%.exe: msixapp.c $(O)/include/winrt/stamp | $(O)
	$(CC$*) $(CFLAGS) -I$(O)/include/winrt -s -o $@ $< -lole32 -lshell32 -ladvapi32 -lruntimeobject
$(O)/msixdll%.dll: msixdll.c | $(O)
	$(CC$*) $(CFLAGS) -shared -s -o $@ $< -Wl,--kill-at
$(O)/msix/stamp: msix.py $(foreach a,32 64,$(O)/msixapp$(a).exe $(O)/msixdll$(a).dll)
	rm -rf $(@D)
	python3 msix.py $(O) $(@D)
	touch $@

# the notification service for the test "toast", a program for Linux
$(O)/notifyd: notifyd.c | $(O)
	$(CC) -O2 -Wall -o $@ $< $(shell pkg-config --cflags --libs dbus-1)

# KMDF_VERSION is the minor version whose headers the driver is built with
KMDF_VERSION ?= 15
WDFWARN = -Wno-multichar -Wno-unknown-pragmas -Wno-unused-function -Wno-attributes -Wno-switch \
	-fms-extensions -D_WIN32_WINNT=0x0A00 -DNTDDI_VERSION=0x0A000000 -I../../kmdf/compat
WDFFLAGS = $(WDFWARN) -DKMDF_VERSION_MAJOR=1 -DKMDF_VERSION_MINOR=$(KMDF_VERSION) \
	-isystem $(KMDF)/src/publicinc/wdf/kmdf/1.$(KMDF_VERSION) \
	-shared -nostdlib -s -Wl,--subsystem,native -Wl,--image-base,0x10000 -Wl,--entry,
WDFLIBS = $(patsubst %,$(KMDF)/$(1)/lib%.a,wdfldr ntoskrnl hal) -lgcc
$(WDFDRIVERS:%=$(O)/%32.sys) $(O)/testhid32.sys $(O)/testnetcx32.sys: $(O)/%32.sys: %.c testwdf.h wdfentry.h | $(O)
	$(CC32) $(CFLAGS) -mrtd $(WDFFLAGS)_WdfDriverEntry -isystem /usr/i686-w64-mingw32/include/ddk -o $@ $< $(LIBCNG) $(call WDFLIBS,i386)
$(WDFDRIVERS:%=$(O)/%64.sys) $(O)/testhid64.sys $(O)/testnetcx64.sys: $(O)/%64.sys: %.c testwdf.h wdfentry.h | $(O)
	$(CC64) $(CFLAGS) $(WDFFLAGS)WdfDriverEntry -isystem /usr/x86_64-w64-mingw32/include/ddk -o $@ $< $(LIBCNG) $(call WDFLIBS,x86_64)

# the driver says itself which version it wants
UMDFFLAGS = $(WDFWARN) -D__USE_MINGW_ANSI_STDIO=0 -DUMDF_VERSION_MAJOR=2 -DUMDF_VERSION_MINOR=33 \
	-isystem $(KMDF)/src/publicinc/wdf/umdf/2.33 -shared -static -s
$(O)/testumdf32.dll $(O)/testhid32.dll: $(O)/%32.dll: %.c testumdf.h testdrv.h umdfentry.h | $(O)
	$(CC32) $(CFLAGS) $(UMDFFLAGS) -o $@ $< -lntdll
$(O)/testumdf64.dll $(O)/testhid64.dll: $(O)/%64.dll: %.c testumdf.h testdrv.h umdfentry.h | $(O)
	$(CC64) $(CFLAGS) $(UMDFFLAGS) -o $@ $< -lntdll
$(O)/testidd32.dll: testidd.c testidd.h testumdf.h testdrv.h umdfentry.h | $(O)
	$(CC32) $(CFLAGS) $(UMDFFLAGS) -o $@ $< -ld3d11 -ldxgi -ldxguid -lntdll
$(O)/testidd64.dll: testidd.c testidd.h testumdf.h testdrv.h umdfentry.h | $(O)
	$(CC64) $(CFLAGS) $(UMDFFLAGS) -o $@ $< -ld3d11 -ldxgi -ldxguid -lntdll

$(foreach a,32 64,$(O)/d3d8$(a).exe $(O)/d3d9$(a).exe): d3dtest.h
$(O)/umdf32.exe $(O)/umdf64.exe: testumdf.h testdrv.h
$(O)/umdf132.exe $(O)/umdf164.exe: testumdf1.h testumdf.h testdrv.h

$(O)/include/wudf/wudfddi.h $(O)/include/wudf/wudfusb.h: $(O)/include/wudf/%.h: $(WINEOBJ)/include/%.h
	mkdir -p $(@D)
	cp $< $@
$(O)/testumdf1%.dll: testumdf1.c testumdf1.def testumdf1.h testumdf.h testdrv.h ../usb/device.h $(O)/include/wudf/wudfddi.h $(O)/include/wudf/wudfusb.h | $(O)
	$(CC$*) $(CFLAGS) -I$(O)/include/wudf -shared -static -s -o $@ $< testumdf1.def -Wl,--kill-at -Wl,--enable-stdcall-fixup -lwinusb -lws2_32 -lole32 -luuid -ladvapi32
$(O)/idd32.exe $(O)/idd64.exe: testidd.h testdrv.h
$(foreach a,32 64,$(O)/wdfhid$(a).exe $(O)/testhid$(a).dll $(O)/testhid$(a).sys): testhid.h
$(O)/d3d1132.exe $(O)/d3d1164.exe: linklib.h
$(O)/usb32.exe $(O)/usb64.exe $(O)/usbdrv32.exe $(O)/usbdrv64.exe: ../usb/device.h
$(foreach a,32 64,$(O)/wdf$(a).exe $(O)/wdfpnp$(a).exe $(O)/drvinst$(a).exe): testwdf.h
$(foreach a,32 64,$(O)/wdfpnp$(a).exe $(O)/drvinst$(a).exe): wdfpnp.h

define console
$(O)/$(1)$(2).exe: $(1).c wintest.h | $(O)
	$$(CC$(2)) $$(CFLAGS) -s -o $$@ $$< $$($(1)_LIBS) $$(LIBS)
endef
$(foreach p,$(filter-out win7 $(CPLUSPLUS),$(CONSOLE)),$(foreach a,32 64,$(eval $(call console,$(p),$(a)))))

define cplusplus
$(O)/$(1)$(2).exe: $(1).cpp wintest.h | $(O)
	$$(CXX$(2)) $$(CFLAGS) -static-libstdc++ -fno-exceptions -fno-rtti -s -o $$@ $$< $$($(1)_LIBS) $$(LIBS)
endef
$(foreach p,$(CPLUSPLUS),$(foreach a,32 64,$(eval $(call cplusplus,$(p),$(a)))))

.PHONY: all
