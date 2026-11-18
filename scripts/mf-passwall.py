#!/usr/bin/env python3
"""Configure and verify the reproducible MF bare + PassWall diagnostic build."""
import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LOCK = json.loads((REPO / 'configs/mf-passwall.lock.json').read_text())
PATCH = REPO / 'patches/pon-drivers/0001-xgpon-optional-stock-bwmap-diagnostic.patch'
REQUIRED = {'luci-app-passwall', 'sing-box', 'naiveproxy', 'kmod-airoha-xpon',
            'kmod-airoha-en7572', 'kmod-airoha-pon-frontend', 'airoha-pond',
            'airoha-ponctl', 'airoha-pon-debug', 'luci-app-pon'}
# PassWall's dns2socks/microsocks/ipt2socks are required helpers, not SS cores.
FORBIDDEN = re.compile(r'^(?:v2ray(?:-.*)?|xray(?:-.*)?|shadowsocks.*|'
                       r'shadow-tls|simple-obfs(?:-.*)?|hysteria(?:-.*)?|'
                       r'trojan(?:-.*)?|tuic(?:-.*)?|ss-local|ss-redir|'
                       r'dae(?:d)?(?:-.*)?|honk(?:-.*)?|openclash|'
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
        assert values.get(f'CONFIG_PACKAGE_luci-app-passwall_INCLUDE_{suffix}') == 'y'
    selected = [k for k, v in values.items()
                if k.startswith('CONFIG_TARGET_DEVICE_airoha_an7583_DEVICE_') and v == 'y']
    assert selected == [f'CONFIG_TARGET_DEVICE_airoha_an7583_DEVICE_{profile}'], selected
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
        autoload = list((image_root / 'etc/modules.d').glob('*airoha-xpon'))
        if len(autoload) != 1:
            raise SystemExit(f'Expected one xPON autoload entry: {autoload}')
        enabled = 'xgpon_stock_bwmap=1' in autoload[0].read_text()
        if enabled != (stock_bwmap == 'true'):
            raise SystemExit('Installed xPON module parameter does not match workflow input')
        (target / f'device-rootfs-{index}.manifest').write_text(listing + '\n')
        print(f'Verified installed device rootfs and BWmap autoload: {image_root}')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('clone', 'feeds', 'patch', 'configure',
                                           'verify-config', 'verify-manifest', 'verify-rootfs', 'metadata'))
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
    elif args.action == 'configure':
        configure(root, args.profile)
    elif args.action == 'verify-config':
        verify_config(root, args.profile)
    elif args.action == 'verify-manifest':
        verify_manifest(root, args.profile)
    elif args.action == 'verify-rootfs':
        verify_image_rootfs(root, args.stock_bwmap)
    elif args.action == 'metadata':
        target = root / 'bin/targets/airoha/an7583'
        target.mkdir(parents=True, exist_ok=True)
        data = dict(LOCK, profile=args.profile, stock_bwmap=args.stock_bwmap == 'true',
                    patch_sha256=hashlib.sha256(PATCH.read_bytes()).hexdigest(),
                    builder_commit=run('git', 'rev-parse', 'HEAD', cwd=REPO))
        (target / 'mf-passwall-build.json').write_text(json.dumps(data, indent=2) + '\n')
        (target / 'final.config').write_bytes((root / '.config').read_bytes())
        (target / 'pon-drivers-applied.diff').write_text(run('git', 'diff', cwd=root / 'feeds/pon_drivers') + '\n')
        (target / 'package-policy.txt').write_text(
            'Variant: bare + PassWall\nProxy cores: sing-box, naiveproxy\n'
            'Excluded: v2ray, xray, shadowsocks/SSR, shadow-tls, simple-obfs, hysteria, trojan, tuic\n'
            'Required PassWall DNS/transparent-proxy helpers are retained.\n')


if __name__ == '__main__':
    main()
