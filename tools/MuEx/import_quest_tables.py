#!/usr/bin/env python3
"""Preserve MuEx quest table records and strictly transcode text for MuMain."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import struct
import sys

from assemble_candidate import digest, validate_paths, write_json

XOR_KEY = (0xFC, 0xCF, 0xAB)
NPC_RECORD = struct.Struct('<I21i')
PROGRESS_RECORD = struct.Struct('<IB9i')
WORD_HEADER = struct.Struct('<ih')
MAX_WORD_BYTES = 1024
MAX_TABLE_BYTES = 16 * 1024 * 1024
SUPPORTED_ENCODINGS = ('gb18030', 'cp936', 'utf-8')


def xor_block(data):
    return bytes(value ^ XOR_KEY[index % len(XOR_KEY)] for index, value in enumerate(data))


def real_path(path):
    path = path.absolute()
    if any(part.is_symlink() for part in (path, *path.parents)):
        raise ValueError(f'Symlinks are not supported: {path}')
    return path.resolve()


def child(directory, name):
    matches = [p for p in directory.iterdir() if p.name.casefold() == name.casefold()]
    if len(matches) != 1:
        raise ValueError(f'Missing or ambiguous input: {directory / name}')
    return real_path(matches[0])


def read_input(path):
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_TABLE_BYTES:
        raise ValueError(f'Input must be a nonempty bounded regular file: {path}')
    data = path.read_bytes()
    if len(data) > MAX_TABLE_BYTES:
        raise ValueError(f'Input changed size during read: {path}')
    return data, dict(path=str(path), bytes=len(data), sha256=hashlib.sha256(data).hexdigest())


def fixed_table(data, layout, label):
    if len(data) % layout.size:
        raise ValueError(f'{label}: truncated record, expected multiples of {layout.size}')
    rows = []
    keys = set()
    for offset in range(0, len(data), layout.size):
        values = layout.unpack(xor_block(data[offset:offset + layout.size]))
        key = values[0]
        if key in keys:
            raise ValueError(f'{label}: duplicate key {key}')
        keys.add(key)
        rows.append(dict(key=key, offset=offset, values=values[1:]))
    return rows


def word_payload(payload, encoding, key):
    if payload and (payload[-1] != 0 or b'\0' in payload[:-1]):
        raise ValueError(f'QuestWords {key}: missing terminator or embedded NUL')
    try:
        text = (payload[:-1] if payload else b'').decode(encoding, errors='strict')
        converted = text.encode('utf-8', errors='strict') + b'\0'
    except UnicodeError as error:
        raise ValueError(f'QuestWords {key}: strict {encoding}/UTF-8 conversion failed: {error}') from error
    if len(converted) > MAX_WORD_BYTES:
        raise ValueError(f'QuestWords {key}: converted payload exceeds client limit {MAX_WORD_BYTES}')
    return converted


def word_table(data, encoding):
    offset, seen, rows, output = 0, set(), [], bytearray()
    while offset < len(data):
        start = offset
        if len(data) - offset < WORD_HEADER.size:
            raise ValueError('QuestWords: truncated header')
        key, length = WORD_HEADER.unpack(xor_block(data[offset:offset + WORD_HEADER.size]))
        offset += WORD_HEADER.size
        if length < 0 or length > MAX_WORD_BYTES or offset + length > len(data):
            raise ValueError(f'QuestWords {key}: invalid or truncated payload length {length}')
        if key in seen:
            raise ValueError(f'QuestWords: duplicate key {key}')
        seen.add(key)
        converted = word_payload(xor_block(data[offset:offset + length]), encoding, key)
        output.extend(xor_block(WORD_HEADER.pack(key, len(converted))))
        output.extend(xor_block(converted))
        offset += length
        rows.append(dict(key=key, source_offset=start, source_bytes=length, utf8_bytes=len(converted)))
    return bytes(output), rows


def check_references(npcs, progress, words):
    keys = {row['key'] for row in words}
    references = []
    for row in npcs:
        # NPC answer pairs alternate text ID and dialogue result, not two text IDs.
        references.append((row['key'], row['values'][0]))
        references.extend((row['key'], value) for value in row['values'][1::2])
    for row in progress:
        references.extend((row['key'], value) for value in row['values'][1:])
    missing = [(owner, value) for owner, value in references if value and value not in keys]
    if missing:
        raise ValueError(f'Quest text references are missing: {missing[:10]}')
    return sum(value != 0 for _, value in references)


def resource_paths(language):
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,15}', language):
        raise ValueError('Language must be a short table-directory identifier')
    return ('Data/Local/NPCDialogue.bmd', 'Data/Local/QuestProgress.bmd',
            'Data/Local/QuestWords.bmd', f'Data/Local/{language}/QuestWords_{language.lower()}.bmd')


def prepare_resources(root, encoding, language):
    if encoding not in SUPPORTED_ENCODINGS:
        raise ValueError(f'Choose an explicit source encoding from {SUPPORTED_ENCODINGS}')
    paths = resource_paths(language)
    local = child(child(root, 'Data'), 'Local')
    data, inputs = {}, {}
    for name in ('NPCDialogue.bmd', 'QuestProgress.bmd', 'QuestWords.bmd'):
        data[name], inputs[name] = read_input(child(local, name))
    npcs = fixed_table(data['NPCDialogue.bmd'], NPC_RECORD, 'NPCDialogue')
    progress = fixed_table(data['QuestProgress.bmd'], PROGRESS_RECORD, 'QuestProgress')
    converted, words = word_table(data['QuestWords.bmd'], encoding)
    count = check_references(npcs, progress, words)
    resources = dict(zip(paths, (data['NPCDialogue.bmd'], data['QuestProgress.bmd'], converted, converted)))
    report = dict(schema_version=1, status='quest-resources-converted-runtime-unverified',
                  source_encoding=encoding, output_encoding='utf-8', language=language, inputs=inputs,
                  records=dict(npc=len(npcs), progress=len(progress), words=len(words)),
                  npc_numbers=dict(Counter(row['key'] >> 16 for row in npcs)),
                  quest_groups=dict(Counter(row['key'] >> 16 for row in progress)),
                  nonzero_text_references=count, word_records=words,
                  limits=['Static table declarations only; no task rewards or server rules inferred',
                          'Explicit source encoding; no automatic detection or replacement characters',
                          'No game execution, server integration, deployment or network access',
                          'Input hashes are sequential reads, not an atomic filesystem snapshot'])
    return resources, report


def export_resources(root, output, encoding, language='Eng'):
    root, output = real_path(root), real_path(output)
    validate_paths(root, root, output)
    resources, report = prepare_resources(root, encoding, language)
    output.mkdir(parents=True, exist_ok=False)
    marker = output / '.quest-import-incomplete'
    marker.write_text('Incomplete quest import; do not use these resources.\n', encoding='utf-8')
    report['files'] = []
    for relative, data in resources.items():
        path = output / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('xb') as target:
            target.write(data)
        report['files'].append(dict(path=relative, bytes=len(data), sha256=digest(path)))
    for item in report['inputs'].values():
        if digest(Path(item['path'])) != item['sha256']:
            raise ValueError(f"Source changed during import: {item['path']}")
    write_json(output / 'quest-import-report.json', report)
    marker.unlink()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--muex', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--source-encoding', choices=SUPPORTED_ENCODINGS, required=True)
    parser.add_argument('--language', default='Eng', help='Match the client legacy table language, not the UI locale')
    args = parser.parse_args()
    try:
        report = export_resources(args.muex, args.output, args.source_encoding, args.language)
    except (ValueError, OSError) as error:
        print(f'Quest import failed: {error}', file=sys.stderr)
        return 1
    print(json.dumps({key: report[key] for key in ('status', 'source_encoding', 'language', 'records', 'nonzero_text_references')}))
    return 0


if __name__ == '__main__':
    sys.exit(main())
