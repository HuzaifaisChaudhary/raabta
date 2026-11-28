"""Interactive local secret setup: python -m app.channels.configure (never accepts keys in argv)."""
import argparse
import getpass
import subprocess
from pathlib import Path

from dotenv import load_dotenv, set_key

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--warm-model', action='store_true', help='Download/load local Urdu transcription model')
    args = parser.parse_args()
    path = ROOT / '.env'
    if args.warm_model:
        load_dotenv(path)
        from .voice import load_model
        load_model()
        print('Local Urdu transcription model is ready.')
        return
    ignored = subprocess.run(['git', 'check-ignore', '-q', '.env'], cwd=ROOT).returncode == 0
    tracked = subprocess.run(['git', 'ls-files', '--error-unmatch', '.env'], cwd=ROOT,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    if not ignored or tracked:
        raise SystemExit('Stop: .env must be ignored and untracked before entering secrets.')
    if not path.exists():
        # Exclusive creation; never replace an existing .env.
        with path.open('x') as file:
            file.write((ROOT / '.env.example').read_text())
    path.chmod(0o600)
    print('Values stay on this machine in ignored .env. Blank keeps the current value.')
    fields = [('ANTHROPIC_API_KEY', True), ('ADMIN_PIN', True),
              ('TWILIO_ACCOUNT_SID', False), ('TWILIO_AUTH_TOKEN', True),
              ('TWILIO_WHATSAPP_FROM', False), ('PUBLIC_BASE_URL', False),
              ('TWILIO_SANDBOX_JOIN_CODE', False)]
    for name, secret in fields:
        value = getpass.getpass(f'{name} (hidden): ') if secret else input(f'{name}: ')
        if value.strip():
            set_key(str(path), name, value.strip())
    path.chmod(0o600)
    print('Saved locally. Restart the app to use the new configuration.')


if __name__ == '__main__':
    main()
