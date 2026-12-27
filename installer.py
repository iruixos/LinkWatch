"""Per-user installation, without a privileged service or Python environment changes."""
import argparse
from pathlib import Path
import os
import shlex
import subprocess
import sys

from linkwatch.core import PROFILE, xdg, config_dir, state_dir
from linkwatch.startup import APP_ID, autostart_enabled, autostart_path, desktop_entry, write_atomic
from linkwatch.traffic import HELPER

PROGRAM_FILES = ('__init__.py', '__main__.py', 'core.py', 'controls.py', 'ipsettings.py', 'linktools.py',
                 'eventinfo.py', 'managerbus.py', 'wireless.py', 'startup.py', 'updates.py', 'app.py', 'brandcredit.py',
                 'ipprofiles.py', 'networkfiles.py', 'profile_access.py', 'profile_helper.py',
                 'activity.py', 'socketdiag.py', 'activitycontroller.py', 'activityview.py',
                 'monitor.py', 'adapterview.py', 'networkinfo.py', 'tunnels.py', 'routes.py', 'usage.py', 'activitystore.py',
                 'usageview.py', 'usageplot.py',
                 'systemtools.py', 'system_dialog.py', 'jobs.py', 'wifi.py', 'wifi_signal.py', 'wifi_access.py',
                 'wifiview.py', 'wifi_editor.py', 'wifi_export.py', 'wifi_distance.py',
                 'wifi_channels.py', 'wifi_vendor.py',
                 'firewall.py', 'firewall_parse.py', 'firewall_access.py', 'firewallview.py',
                 'firewall_editor.py', 'firewall_history.py', 'firewall_session.py', 'firewall_helper.py', 'threats.py', 'threatwatch.py',
                 'list_sources.py', 'list_editor.py', 'list_rules.py',
                 'brandheader.py', 'header_art.py', 'appearance.py', 'preferences.py', 'preference_widgets.py',
                 'trace.py', 'traceaxi.py', 'tracegraph.py', 'tracewidgets.py', 'tracepages.py',
                 'traffic.py', 'trafficgraph.py', 'discovery.py', 'hardware.py', 'neighbors.py', 'icon.svg',
                 'brand-cube.svg', 'brand-wordmark.svg', 'network-hardware.svg', 'skyline.png')
SUPPORT_FILES = ('README.md', 'CHANGELOG.md', 'RELEASE_NOTES.md', 'TESTING.md', 'LICENSE',
                 'docs/axi-design.txt', 'docs/dashboard.png', 'docs/readme-header.png', 'docs/preferences.png',
                 'docs/monitoring.md', 'docs/network-settings.md', 'docs/event-explanation.png',
                 'docs/ip-settings.png', 'docs/ip-review.png', 'docs/router.png', 'docs/wifi-overlap.png',
                 'docs/general.png', 'docs/preferences-adapters.png',
                 'docs/firewall.md', 'docs/firewall.png', 'docs/firewall-review.png', 'docs/firewall-alerts.png',
                 'docs/firewall-snapshots.png', 'docs/firewall-restore.png', 'docs/preferences-firewall.png',
                 'docs/firewall-admin.png', 'docs/firewall-profiles.png', 'docs/firewall-profile-review.png',
                 'docs/firewall-adapter-list.png', 'docs/firewall-custom.png',
                 'docs/rule-traffic.png', 'docs/rule-endpoints.png', 'docs/rule-review.png',
                 'docs/rule-lists.png', 'docs/rule-lists-review.png', 'docs/garnet-picker.png',
                 'docs/lists.png', 'docs/list-editor.png', 'docs/activity-trusted.png',
                 'docs/activity-matches.png', 'docs/activity-related-port.png', 'docs/activity-app-matches.png',
                 'docs/wifi.md', 'docs/wifi.png', 'docs/wifi-both.png', 'docs/wifi-compare.png', 'docs/wifi-review.png', 'docs/wifi-edit.png',
                 'docs/wifi-feet.png', 'docs/wifi-distance.png', 'docs/wifi-calibrate.png',
                 'docs/legacy.png', 'docs/monitor.png', 'docs/socket-inspector.png',
                 'docs/adapters.png', 'docs/connections.png', 'docs/applications.png', 'docs/usage.png',
                 'docs/skyline-dashboard.png', 'docs/developer-dashboard.png', 'docs/highlights.png',
                 'docs/theme-headers.png', 'docs/update-ready.png',
                 'docs/update-installed.png', 'docs/update-home.png', 'docs/update-versions.png',
                 'UPDATES.md',
                 'uninstall.sh', 'installer.py',
                 'install-traffic-helper.sh', 'native/traffic-counter.c')


def install_options(arguments):
    parser = argparse.ArgumentParser(prog='./install.sh', allow_abbrev=False)
    startup = parser.add_mutually_exclusive_group()
    startup.add_argument('--autostart', dest='autostart', action='store_const', const='--autostart',
                         help='start LinkWatch at login')
    startup.add_argument('--no-autostart', dest='autostart', action='store_const', const='--no-autostart',
                         help='disable login autostart')
    helper = parser.add_mutually_exclusive_group()
    helper.add_argument('--with-traffic-helper', dest='traffic_helper', action='store_true',
                        help='install or repair the system counter for Local only and Internet only using sudo')
    helper.add_argument('--without-traffic-helper', dest='traffic_helper', action='store_false',
                        help='skip traffic helper setup')
    parser.set_defaults(autostart='', traffic_helper=None)
    return parser.parse_args(arguments)


def setup_traffic_helper(requested):
    if requested is False or (requested is None and os.access(HELPER, os.X_OK)):
        return
    root, _, _ = locations()
    script = root / 'install-traffic-helper.sh'
    command = ['sudo', str(script)]
    if requested is None:
        if sys.stdin.isatty() and sys.stdout.isatty():
            print('Local only and Internet only need a system-wide traffic counter. Setup uses sudo.')
            try:
                requested = input('Install the traffic counter now? [y/N] ').strip().lower() in ('y', 'yes')
            except EOFError:
                requested = False
        if not requested:
            print(f'To enable Local only and Internet only later, run:\n  {shlex.join(command)}')
            return
    try:
        subprocess.run(command, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise RuntimeError(f'LinkWatch is installed. Traffic helper setup failed. To retry, run:\n'
                           f'  {shlex.join(command)}') from exc


def locations():
    data = xdg('XDG_DATA_HOME', '.local/share')
    return (data / PROFILE, data / 'applications' / f'{APP_ID}.desktop',
            autostart_path())


def install(autostart):
    root, menu, startup = locations()
    root.mkdir(parents=True, exist_ok=True)
    source = Path(__file__).resolve().parent
    if (source / 'linkwatch').resolve() == (root / 'linkwatch').resolve():
        raise ValueError('Extract the release archive into a separate directory before installing.')
    # Validate the complete distribution and launcher paths before replacing installed files.
    files = {Path('linkwatch') / name: 0o644 for name in PROGRAM_FILES}
    files.update({Path(name): 0o755 if name.endswith('.sh') else 0o644 for name in SUPPORT_FILES})
    contents = {path: (source / path).read_bytes() for path in files}
    menu_entry = desktop_entry(root)
    for path, mode in files.items():
        write_atomic(root / path, contents[path], mode)
    launcher = '#!/bin/sh\ncd ' + shlex.quote(str(root)) + ' || exit 1\nexec /usr/bin/python3 -m linkwatch "$@"\n'
    write_atomic(root / 'linkwatch-launch', launcher, 0o755)
    write_atomic(menu, menu_entry)
    if autostart == '--no-autostart':
        startup.unlink(missing_ok=True)
    else:
        # Upgrade only an exact copy of our old launcher. Keep disabled,
        # customised and AppImage entries intact on a normal source upgrade.
        entry = desktop_entry(root, True)
        legacy = entry.replace(' --login\n', ' --minimized\n')
        if autostart == '--autostart' or (startup.is_file() and startup.read_bytes() == legacy.encode()):
            write_atomic(startup, entry)
    print(f'Installed to: {root}\nApplication menu: {menu}\nLogin autostart: {"enabled" if autostart_enabled() else "disabled"}')
    print(f'Launch from your application menu, or run:\n  {shlex.quote(str(root / "linkwatch-launch"))}')
    print('Existing settings and event history were preserved. Quit and relaunch any running LinkWatch instance.')


def uninstall():
    root, menu, startup = locations()
    menu.unlink(missing_ok=True)
    startup.unlink(missing_ok=True)
    # Remove only installed program files, not state, config, or arbitrary files.
    for name in ('linkwatch-launch', *SUPPORT_FILES):
        (root / name).unlink(missing_ok=True)
    for name in PROGRAM_FILES:
        (root / 'linkwatch' / name).unlink(missing_ok=True)
    for path, modules in ((root / 'linkwatch' / '__pycache__', PROGRAM_FILES),
                          (root / '__pycache__', ('installer.py',))):
        if path.is_dir() and not path.is_symlink():
            for name in modules:
                if name.endswith('.py'):
                    for item in path.glob(f'{Path(name).stem}.*.pyc'):
                        if item.is_file():
                            item.unlink()
            try:
                path.rmdir()
            except OSError:
                pass
    for path in (root / 'linkwatch', root / 'docs', root / 'native', root):
        try:
            path.rmdir()
        except OSError:
            pass
    print(f'Program removed. Settings and event history preserved:\n  {config_dir()}\n  {state_dir()}')
    print('Quit any running LinkWatch instance through its tray menu.')


if __name__ == '__main__':
    if os.geteuid() == 0:
        sys.exit('Run this installer as your desktop user, not as root.')
    try:
        if sys.argv[1:] == ['uninstall']:
            uninstall()
        elif sys.argv[1:2] == ['install']:
            options = install_options(sys.argv[2:])
            install(options.autostart)
            setup_traffic_helper(options.traffic_helper)
        else:
            sys.exit('Use install.sh or uninstall.sh.')
    except RuntimeError as exc:
        sys.exit(str(exc))
    except (OSError, ValueError) as exc:
        sys.exit(f'Installation operation failed: {exc}')
