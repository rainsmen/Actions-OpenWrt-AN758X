# MF bare + PassWall diagnostic build

Run **Actions → Build MF bare + PassWall → Run workflow**. The default profile is
`nokia_xg-040g-mf-ubi`; choose `nokia_xg-040g-mf` for the stock partition layout.
The images use different flash layouts.

This build includes LuCI, the PON drivers and diagnostic tools, and PassWall with
**sing-box and naiveproxy**. It excludes independent V2Ray/Xray, Shadowsocks/SSR,
shadow-tls, simple-obfs, Hysteria, Trojan and TUIC cores. PassWall's required DNS
and transparent proxy helpers (including dns2socks, microsocks and ipt2socks) remain.
Sing-box's own supported protocols do not install separate proxy core packages.
OpenClash, dae and honk are not included. Naiveproxy's pinned package recipe uses
an upstream prebuilt binary rather than building Chromium on the runner.

The workflow uses `configs/mf-passwall.lock.json` to pin PonWrt and every feed.
It applies `patches/pon-drivers/0001-xgpon-optional-stock-bwmap-diagnostic.patch`
to the pinned PON driver feed. Final Kconfig, the base manifest and the installed per-device rootfs must pass
package checks before the firmware artifact is uploaded. The installed sing-box/naive
binaries and the driver autoload parameter are also verified.

**Experimental BWmap baseline:** the default `stock_bwmap=true` input adds
`xgpon_stock_bwmap=1` to the driver's generated module autoload entry. At each
XG-PON MAC initialization this selects the stock `DBG_BWM_CHK_CTRL=0x00820000`
value and logs its previous value. The patch's driver parameter defaults to off;
choose `stock_bwmap=false` to build the comparison firmware. Disabling the write
does not undo a value left in hardware by an earlier boot. Control startup
conditions and record the original register value when comparing builds.

This is a candidate compatibility experiment, not a verified universal O2_3 fix.
It does not force OMCC 0x86: that remains a separate option in LuCI for controlled
comparisons. No per-device BOSA/RI data is included; restore the device's own board
data through the normal PonWrt procedure.

Download the `PonWrt-…-bare-passwall-singbox-naive-…` artifact after success.
It includes the firmware, manifests, buildinfo files, final configuration, pinned
commits, applied driver diff and SHA256 sums. Diagnostics are uploaded separately,
including on failed builds. The original general-purpose workflow remains
available; use the dedicated workflow for this package policy and PON patch.

## Preserved PPPoE behavior and package policy

Source and feed SHAs remain unchanged. The pinned MF PPPoE fix keeps RX ring 4
at 128 descriptors and the small-ring fallback at 32. The build verifies the
original patch and ring 4 in the prepared kernel. PPP, PPPoE, macvlan, netifd and
LuCI PPP support are required in the config, manifest and installed rootfs.
WAN credentials, VLANs and dial settings are not rewritten.

Generated package indexes are cleared and rebuilt after patches, without advancing
feeds. Missing requested packages fail early. All PassWall core options other than
SingBox and NaiveProxy are rejected, along with dae, daeuniverse, honk and the
other excluded proxy packages.

## PPE diagnostics

The build adapts the cached occupancy idea from zhoufla's PonWrt patch 939. It
does not import patch 937's RX sampling, hardware-write controls or NPU reload
endpoints. Allocation, DRAM enable state, bind thresholds and conntrack settings
stay at the pinned baseline. Debugfs is explicitly enabled.

Run `mf-pon-status` on the router to read PPE configuration, bind thresholds,
PON MAC/datapath counters and `/sys/kernel/debug/ppe/usage`. The occupancy is
labeled `source=software_shadow`: SRAM software mirrors can be stale after
hardware aging. This is not live hardware occupancy or an offload percentage.

Run `mf-pon-status --hardware` to read `ppe/usage_hw` instead. It manually reads
each SRAM entry through the existing locked read interface. It can take noticeable
time and briefly competes for the PPE lock; no LuCI or background service polls it.
Both views cache for 30 seconds per PPE instance, yield during scans, report age
and failed reads, and cover only allocated SRAM indices. They are non-atomic
snapshots. No 64K mode or DRAM index-hole assumptions are used. Added files are
read-only; the helper never writes debugfs controls, changes UCI or restarts PON.

## Build and artifact checks

Shell steps use Bash with pipefail, so tee cannot hide a failing make. Checks
verify PPE diagnostic strings in the compiled kernel object and the installed
helper. Upload requires a final sysupgrade image, its FIT header, matching image
hashes in profiles.json and valid generated sha256sums. Image names are preserved.
After final metadata collection, delivered checksum files are regenerated and
verified. The applied PPE patch and its hash are included with the existing locked
source metadata and BWmap diff. CI compilation does not establish OLT compatibility
or forwarding performance; these require the device and line.
