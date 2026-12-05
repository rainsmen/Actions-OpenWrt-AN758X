#!/usr/bin/env python3
"""Configure and verify the reproducible MF bare + PassWall diagnostic build."""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LOCK = json.loads((REPO / 'configs/mf-passwall.lock.json').read_text())
PATCH = REPO / 'patches/pon-drivers/0001-xgpon-optional-stock-bwmap-diagnostic.patch'
PPE_PATCH = REPO / 'patches/ponwrt/950-net-airoha-mf-ppe-readonly-usage.patch'
RX_PATCH = 'target/linux/airoha/patches-6.18/182-v7.4-net-airoha-grow-the-small-RX-rings.patch'
PPP_REQUIRED = {'kmod-macvlan', 'kmod-ppp', 'kmod-pppoe', 'kmod-pppox',
                'kmod-slhc', 'luci-proto-ppp', 'netifd', 'ppp', 'ppp-mod-pppoe'}
REQUIRED = {'luci-app-passwall', 'sing-box', 'naiveproxy', 'kmod-airoha-xpon',
            'kmod-airoha-en7572', 'kmod-airoha-pon-frontend', 'airoha-pond',
            'airoha-ponctl', 'airoha-pon-debug', 'luci-app-pon'} | PPP_REQUIRED
# PassWall's dns2socks/microsocks/ipt2socks are required helpers, not SS cores.
FORBIDDEN = re.compile(r'^(?:v2ray(?:-.*)?|xray(?:-.*)?|shadowsocks.*|'
                       r'shadow-tls|simple-obfs(?:-.*)?|hysteria(?:-.*)?|'
                       r'trojan(?:-.*)?|tuic(?:-.*)?|ss-local|ss-redir|'
                       r'dae(?:d|universe)?(?:-.*)?|honk(?:-.*)?|openclash|'
                       r'luci-app-(?:passwall2|openclash|dae.*|honk|nikki|momo))$')


def run(*args, cwd=None):
    return subprocess.check_output(args, cwd=cwd, text=True).strip()


def config_values(path):
    values = {}
    for line in path.read_text().splitlines():
        match = re.match(r'^(CONFIG_[\w.-]+)=(.*?)(?:\s+#.*)?$', line)
        if match:
            values[match[1]] = match[2].strip()
        else:
            match = re.match(r'^# (CONFIG_[\w.-]+) is not set', line)
            if match:
                values[match[1]] = 'n'
    return values


def verify_baseline(root):
    actual = run('git', 'rev-parse', 'HEAD', cwd=root)
    if actual != LOCK['source']['commit']:
        raise SystemExit(f'Unexpected source SHA: {actual}')
    expected = subprocess.check_output(['git', 'show', f'HEAD:{RX_PATCH}'], cwd=root)
    if (root / RX_PATCH).read_bytes() != expected:
        raise SystemExit('The pinned PPPoE RX-ring fix was changed')
    if b'(_n) ==  4 ? 128' not in expected:
        raise SystemExit('Pinned source lacks the MF PPPoE RX-ring fix')


def rebuild_indexes(root):
    # Clear generated indexes only. Do not remove package sources or advance feeds.
    for directory in [root / 'tmp', *root.glob('feeds/*.tmp')]:
        for pattern in ('.packageinfo', '.packagedeps', '.config-package.in',
                        '.config-feeds.in', 'info/.packageinfo-*',
                        'info/.files-packageinfo*'):
            for path in directory.glob(pattern):
                if path.is_file() or path.is_symlink():
                    path.unlink()
    subprocess.check_call(['./scripts/feeds', 'update', '-i', '-a'], cwd=root)
    packages = set()
    for path in (root / 'feeds').glob('*.index'):
        packages.update(re.findall(r'^Package: (\S+)', path.read_text(), re.M))
    feed_required = REQUIRED - PPP_REQUIRED
    missing = sorted(feed_required - packages)
    if missing:
        raise SystemExit(f'Packages missing from rebuilt feed indexes: {missing}')
    print('Verified rebuilt feed indexes; all requested feed packages exist')


def configure(root, profile):
    values = config_values(REPO / f'configs/{profile}.config')
    for name in list(values):
        if name.startswith('CONFIG_PACKAGE_') and FORBIDDEN.fullmatch(name[15:]):
            values[name] = 'n'
        if name.startswith('CONFIG_TARGET_DEVICE_airoha_an7583_DEVICE_'):
            values[name] = 'n'
    values[f'CONFIG_TARGET_DEVICE_airoha_an7583_DEVICE_{profile}'] = 'y'
    # Preserve an empty device package list as a string, rather than boolean n.
    for candidate in ('nokia_xg-040g-mf', 'nokia_xg-040g-mf-ubi'):
        values[f'CONFIG_TARGET_DEVICE_PACKAGES_airoha_an7583_DEVICE_{candidate}'] = '""'
    for symbol in ('ALL', 'ALL_KMODS', 'ALL_NONSHARED', 'SDK', 'IB', 'TARGET_ALL_PROFILES'):
        values[f'CONFIG_{symbol}'] = 'n'
    for package in REQUIRED | {'luci-i18n-passwall-zh-cn', 'luci-i18n-base-zh-cn',
                               'luci-i18n-firewall-zh-cn', 'dnsmasq-full', 'ip-full'}:
        values[f'CONFIG_PACKAGE_{package}'] = 'y'
    values['CONFIG_PACKAGE_dnsmasq'] = 'n'
    # An optional third-party NPU status app is absent from this minimal build.
    values['CONFIG_PACKAGE_luci-app-airoha-npu'] = 'n'
    makefile = root / 'feeds/passwall_luci/luci-app-passwall/Makefile'
    options = set(re.findall(r'config PACKAGE_\$\(PKG_NAME\)_(INCLUDE_\w+)', makefile.read_text()))
    expected = {'INCLUDE_SingBox', 'INCLUDE_NaiveProxy'}
    if not expected <= options:
        raise SystemExit('PassWall core option names changed')
    for option in options:
        values[f'CONFIG_PACKAGE_luci-app-passwall_{option}'] = 'y' if option in expected else 'n'
    values['CONFIG_PACKAGE_luci-app-passwall_Nftables_Transparent_Proxy'] = 'y'
    values['CONFIG_PACKAGE_luci-app-passwall_Iptables_Transparent_Proxy'] = 'n'
    values['CONFIG_CCACHE'] = 'y'
    values['CONFIG_KERNEL_DEBUG_FS'] = 'y'
    values['CONFIG_CCACHE_DIR'] = '"/workdir/ccache"'
    values['CONFIG_VERSIONOPT'] = 'y'
    values['CONFIG_VERSION_DIST'] = '"PonWrt"'
    values['CONFIG_VERSION_NICK'] = '"MF bare PassWall BWmap diagnostic"'
    (root / '.config').write_text(''.join(
        f'# {key} is not set\n' if value == 'n' else f'{key}={value}\n'
        for key, value in sorted(values.items())))


def verify_config(root, profile):
    values = config_values(root / '.config')
    missing = sorted(p for p in REQUIRED if values.get(f'CONFIG_PACKAGE_{p}') != 'y')
    forbidden = sorted(k[15:] for k, v in values.items()
                       if k.startswith('CONFIG_PACKAGE_') and v in ('y', 'm')
                       and FORBIDDEN.fullmatch(k[15:]))
    if missing or forbidden:
        raise SystemExit(f'Invalid final config: missing={missing}, forbidden={forbidden}')
    for suffix in ('SingBox', 'NaiveProxy'):
        if values.get(f'CONFIG_PACKAGE_luci-app-passwall_INCLUDE_{suffix}') != 'y':
            raise SystemExit(f'Missing PassWall core selection: {suffix}')
    extra = [k for k, v in values.items() if v in ('y', 'm')
             and k.startswith('CONFIG_PACKAGE_luci-app-passwall_INCLUDE_')
             and k.rsplit('INCLUDE_', 1)[1] not in ('SingBox', 'NaiveProxy')]
    if extra or values.get('CONFIG_KERNEL_DEBUG_FS') != 'y':
        raise SystemExit(f'Unexpected PassWall core options or disabled debugfs: {extra}')
    selected = [k for k, v in values.items()
                if k.startswith('CONFIG_TARGET_DEVICE_airoha_an7583_DEVICE_') and v == 'y']
    if selected != [f'CONFIG_TARGET_DEVICE_airoha_an7583_DEVICE_{profile}']:
        raise SystemExit(f'Unexpected selected devices: {selected}')
    print('Verified final config: MF only; PassWall + sing-box + naiveproxy; excluded cores absent')


def verify_manifest(root, profile):
    target = root / 'bin/targets/airoha/an7583'
    manifests = list(target.glob(f'*{profile}.manifest'))
    if len(manifests) != 1:
        raise SystemExit(f'Expected one {profile} manifest, found {manifests}')
    packages = {line.split()[0] for line in manifests[0].read_text().splitlines() if line.strip()}
    missing = sorted(REQUIRED - packages)
    forbidden = sorted(p for p in packages if FORBIDDEN.fullmatch(p))
    if missing or forbidden:
        raise SystemExit(f'Invalid image: missing={missing}, forbidden={forbidden}')
    print(f'Verified image manifest: {manifests[0].name}')


def verify_image_rootfs(root, stock_bwmap):
    # The standard .manifest describes root.orig, before per-device packages.
    roots = [p for p in root.glob('build_dir/target-*/linux-*/target-dir-*')
             if (p / 'lib/apk/db').is_dir()]
    if not roots:
        raise SystemExit('No per-device APK rootfs found for image verification')
    target = root / 'bin/targets/airoha/an7583'
    for index, image_root in enumerate(sorted(roots), 1):
        listing = run(str(root / 'staging_dir/host/bin/apk'), '--root', str(image_root),
                      '--no-logfile', 'list', '--quiet', '--manifest', '--no-network',
                      '--repositories-file', '/dev/null')
        packages = {line.split()[0] for line in listing.splitlines() if line.strip()}
        missing = sorted(REQUIRED - packages)
        forbidden = sorted(p for p in packages if FORBIDDEN.fullmatch(p))
        if missing or forbidden:
            raise SystemExit(f'Invalid device rootfs: {image_root}: '
                             f'missing={missing}, forbidden={forbidden}')
        for binary in ('sing-box', 'naive'):
            if not (image_root / 'usr/bin' / binary).is_file():
                raise SystemExit(f'Missing installed binary: {binary}')
        helper = image_root / 'usr/sbin/mf-pon-status'
        if (not helper.is_file() or not helper.stat().st_mode & 0o111 or
                helper.read_bytes() != (REPO / 'files-mf/usr/sbin/mf-pon-status').read_bytes()):
            raise SystemExit('Missing or changed installed MF diagnostic helper')
        autoload = list((image_root / 'etc/modules.d').glob('*airoha-xpon'))
        if len(autoload) != 1:
            raise SystemExit(f'Expected one xPON autoload entry: {autoload}')
        enabled = 'xgpon_stock_bwmap=1' in autoload[0].read_text()
        if enabled != (stock_bwmap == 'true'):
            raise SystemExit('Installed xPON module parameter does not match workflow input')
        (target / f'device-rootfs-{index}.manifest').write_text(listing + '\n')
        print(f'Verified installed device rootfs and BWmap autoload: {image_root}')


def verify_artifacts(root, profile):
    target = root / 'bin/targets/airoha/an7583'
    data = json.loads((target / 'profiles.json').read_text())
    profile_data = data['profiles'].get(profile)
    if not profile_data:
        raise SystemExit(f'Missing image profile: {profile}')
    images = profile_data.get('images', [])
    upgrades = [x for x in images if x.get('type') == 'sysupgrade']
    if not upgrades:
        raise SystemExit('No final sysupgrade image in profiles.json')
    checked = []
    for entry in images:
        name = entry['name']
        if Path(name).name != name:
            raise SystemExit(f'Invalid artifact name: {name}')
        path = target / name
        if not path.is_file() or path.stat().st_size < 4096:
            raise SystemExit(f'Missing or truncated final image: {name}')
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != entry.get('sha256'):
            raise SystemExit(f'profiles.json SHA256 mismatch: {name}')
        if name.endswith('.itb') and path.read_bytes()[:4] != bytes.fromhex('d00dfeed'):
            raise SystemExit(f'Invalid FIT header: {name}')
        checked.append(name)
    # Keep upstream names so sha256sums/profiles.json stay usable together.
    subprocess.check_call(['sha256sum', '--check', '--strict', 'sha256sums'], cwd=target)
    print('Verified final images, profile hashes and sha256sums: ' + ', '.join(checked))


def verify_kernel(root):
    candidates = list(root.glob('build_dir/target-*/linux-*/linux-*/drivers/net/ethernet/airoha/airoha_ppe_debugfs.o'))
    if len(candidates) != 1:
        raise SystemExit(f'Expected one compiled PPE debugfs object: {candidates}')
    obj = candidates[0]
    if b'hardware_readback' not in obj.read_bytes() or b'software_shadow' not in obj.read_bytes():
        raise SystemExit('PPE diagnostics were not compiled into the kernel object')
    header = (obj.parent / 'airoha_eth.h').read_text()
    if not re.search(r'\(_n\)\s*==\s*4\s*\?\s*128', header):
        raise SystemExit('Prepared kernel lost the PPPoE RX ring fix')
    print(f'Verified compiled PPE diagnostics and preserved PPPoE RX ring: {obj}')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('clone', 'feeds', 'patch', 'configure',
                                           'indexes', 'verify-config', 'verify-manifest',
                                           'verify-rootfs', 'verify-artifacts', 'verify-kernel', 'metadata'))
    parser.add_argument('root', type=Path)
    parser.add_argument('--profile', choices=('nokia_xg-040g-mf', 'nokia_xg-040g-mf-ubi'),
                        default='nokia_xg-040g-mf-ubi')
    parser.add_argument('--stock-bwmap', choices=('true', 'false'), default='true')
    args = parser.parse_args()
    root = args.root.resolve()
    if args.action == 'clone':
        root.mkdir(parents=True, exist_ok=False)
        subprocess.check_call(['git', 'init', str(root)])
        subprocess.check_call(['git', 'remote', 'add', 'origin', LOCK['source']['url']], cwd=root)
        subprocess.check_call(['git', 'fetch', '--depth=1', 'origin', LOCK['source']['commit']], cwd=root)
        subprocess.check_call(['git', 'checkout', '--detach', 'FETCH_HEAD'], cwd=root)
    elif args.action == 'feeds':
        # First feed wins on duplicate package names, as recommended by PassWall.
        order = ['passwall_packages', 'passwall_luci'] + [
            key for key in LOCK['feeds'] if not key.startswith('passwall_')]
        (root / 'feeds.conf.default').write_text(''.join(
            f"src-git {name} {LOCK['feeds'][name]['url']}^{LOCK['feeds'][name]['commit']}\n"
            for name in order))
    elif args.action == 'patch':
        verify_baseline(root)
        for name, spec in LOCK['feeds'].items():
            actual = run('git', 'rev-parse', 'HEAD', cwd=root / 'feeds' / name)
            if actual != spec['commit']:
                raise SystemExit(f'Unexpected {name} SHA: {actual}')
        drivers = root / 'feeds/pon_drivers'
        subprocess.check_call(['git', 'apply', '--check', str(PATCH)], cwd=drivers)
        subprocess.check_call(['git', 'apply', str(PATCH)], cwd=drivers)
        if args.stock_bwmap == 'true':
            path = drivers / 'airoha-xpon/Makefile'
            text = path.read_text()
            needle = '  AUTOLOAD:=$(call AutoProbe,airoha-xpon)\n'
            assert text.count(needle) == 1
            path.write_text(text.replace(needle, needle + '  MODPARAMS:=xgpon_stock_bwmap=1\n'))
        destination = root / 'target/linux/airoha/patches-6.18' / PPE_PATCH.name
        if destination.exists():
            raise SystemExit(f'Diagnostic patch already exists: {destination}')
        shutil.copy2(PPE_PATCH, destination)
        shutil.copytree(REPO / 'files-mf', root / 'files', dirs_exist_ok=True)
    elif args.action == 'indexes':
        rebuild_indexes(root)
    elif args.action == 'configure':
        configure(root, args.profile)
    elif args.action == 'verify-config':
        verify_config(root, args.profile)
    elif args.action == 'verify-manifest':
        verify_manifest(root, args.profile)
    elif args.action == 'verify-rootfs':
        verify_image_rootfs(root, args.stock_bwmap)
    elif args.action == 'verify-artifacts':
        verify_artifacts(root, args.profile)
    elif args.action == 'verify-kernel':
        verify_kernel(root)
    elif args.action == 'metadata':
        target = root / 'bin/targets/airoha/an7583'
        target.mkdir(parents=True, exist_ok=True)
        data = dict(LOCK, profile=args.profile, stock_bwmap=args.stock_bwmap == 'true',
                    patch_sha256=hashlib.sha256(PATCH.read_bytes()).hexdigest(),
                    ppe_patch_sha256=hashlib.sha256(PPE_PATCH.read_bytes()).hexdigest(),
                    pppoe_rx_patch_sha256=hashlib.sha256((root / RX_PATCH).read_bytes()).hexdigest(),
                    builder_commit=run('git', 'rev-parse', 'HEAD', cwd=REPO))
        (target / 'mf-passwall-build.json').write_text(json.dumps(data, indent=2) + '\n')
        (target / 'final.config').write_bytes((root / '.config').read_bytes())
        (target / 'pon-drivers-applied.diff').write_text(run('git', 'diff', cwd=root / 'feeds/pon_drivers') + '\n')
        shutil.copy2(PPE_PATCH, target / PPE_PATCH.name)
        (target / 'package-policy.txt').write_text(
            'Variant: bare + PassWall\nProxy cores: sing-box, naiveproxy\n'
            'Excluded: v2ray, xray, shadowsocks/SSR, shadow-tls, simple-obfs, hysteria, trojan, tuic\n'
            'Required PassWall DNS/transparent-proxy helpers are retained.\n')


if __name__ == '__main__':
    main()
