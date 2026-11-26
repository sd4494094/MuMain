"""Check diagnostic strings in the actual linked player/developer executable."""
import argparse
import mmap
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--client', type=Path, required=True)
    parser.add_argument('--enabled', choices=('ON', 'OFF'), required=True)
    args = parser.parse_args()
    # wchar_t is UTF-16 on Windows and UTF-32 on Linux. Narrow strings are checked too.
    markers = ('Package Seq : %d', 'Display Seq : %d', 'Script Ver. %d.%d.%d',
               'Banner Ver. %d.%d.%d')
    with args.client.open('rb') as client, mmap.mmap(client.fileno(), 0, access=mmap.ACCESS_READ) as binary:
        present = [marker for marker in markers if any(
            binary.find(marker.encode(encoding)) >= 0
            for encoding in ('ascii', 'utf-16-le', 'utf-16-be', 'utf-32-le', 'utf-32-be'))]
    expected = args.enabled == 'ON'
    if (expected and len(present) != len(markers)) or (not expected and present):
        raise SystemExit(f'Cash-shop diagnostics {args.enabled}: found {present!r} in {args.client}')
    print(f'PASS: cash-shop diagnostics {args.enabled}, {len(present)}/{len(markers)} markers present')


if __name__ == '__main__':
    main()
