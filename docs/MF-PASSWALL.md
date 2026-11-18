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
