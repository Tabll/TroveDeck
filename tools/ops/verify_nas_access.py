"""Verify project SMB tree access without listing unrelated shares or their files."""

import json
import re
import subprocess

SHARES = {
    'knowledge': True, 'knowledge-backup': True,
    'ActiveBackupforBusiness': False, 'chat': False, 'DeveloperTools': False,
    'docker': False, 'homes': False, 'MailPlus': False, 'photo': False,
    'PlexMediaServer': False, 'SystemFiles': False, 'TimeMachine': False,
    'web': False, 'web_packages': False,
}


def main():
    reports = []
    for share, allowed in SHARES.items():
        result = subprocess.run(
            ['smbclient', '//nas/' + share, '-A', '/srv/knowledgecenter/private/nas-smb.credentials',
             '--client-protection=encrypt', '--option=client min protocol=SMB3', '-c', 'quit'],
            capture_output=True, text=True, timeout=15,
        )
        errors = sorted(set(re.findall(r'NT_STATUS_[A-Z_]+', result.stdout + result.stderr)))
        success = result.returncode == 0 if allowed else 'NT_STATUS_ACCESS_DENIED' in errors
        reports.append({'share': share, 'expected': 'allow' if allowed else 'deny',
                        'passed': success, 'error_codes': errors})
        if allowed and not success:
            # Do not repeatedly retry an invalid credential and lock the account.
            break
    print(json.dumps(reports, indent=2))
    raise SystemExit(0 if len(reports) == len(SHARES) and all(item['passed'] for item in reports) else 1)


if __name__ == '__main__':
    main()
