"""Install distribution SMB client tools without adding an SMB server."""

import os
import shutil
import subprocess


def main():
    packages = [
        package for command, package in [('mount.cifs', 'cifs-utils'), ('smbclient', 'smbclient')]
        if not shutil.which(command)
    ]
    if not packages:
        print('SMB client tools are already installed.')
        return
    if os.geteuid() != 0:
        raise SystemExit('Run as root.')
    environment = dict(os.environ, DEBIAN_FRONTEND='noninteractive')
    subprocess.run(['apt-get', 'update', '-qq'], env=environment, check=True)
    subprocess.run(
        ['apt-get', 'install', '-y', '--no-install-recommends', '--no-upgrade', *packages],
        env=environment, check=True,
    )
    print('SMB client tools installed; no NAS or application configuration changed.')


if __name__ == '__main__':
    main()
