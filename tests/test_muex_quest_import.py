#!/usr/bin/env python3
"""Conversion behavior, damaged inputs and candidate provenance, without a game process."""
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools/MuEx'))
from assemble_candidate import assemble
from import_quest_tables import export_resources

# Independent wire encoder/reader: XOR starts again at each record/header/payload.
def wire(data):
    key = b'\xfc\xcf\xab'
    return bytes(value ^ key[index % 3] for index, value in enumerate(data))


def words(rows, encoding='gb18030'):
    output = b''
    for key, text in rows:
        raw = text.encode(encoding) + b'\0'
        output += wire(struct.pack('<ih', key, len(raw))) + wire(raw)
    return output


def read_words(path):
    raw = path.read_bytes(); offset = 0; result = []
    while offset < len(raw):
        key, length = struct.unpack('<ih', wire(raw[offset:offset+6])); offset += 6
        payload = wire(raw[offset:offset+length]); offset += length
        result.append((key, payload[:-1].decode('utf-8')))
        assert payload[-1] == 0
    assert offset == len(raw)
    return result


class QuestImportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.original = self.base / 'original'; self.local = self.original / 'Data/Local'
        self.local.mkdir(parents=True)
        self.output = self.base / 'output'
        self.npc = wire(struct.pack('<I21i', 257 << 16, 101, 102, 901, *([0] * 18)))
        self.progress = wire(struct.pack('<IB9i', (18 << 16) | 1, 0, 101, 0, 102, 0, 0, 0, 0, 103, 104))
        (self.local / 'NPCDialogue.bmd').write_bytes(self.npc)
        (self.local / 'QuestProgress.bmd').write_bytes(self.progress)
        (self.local / 'QuestWords.bmd').write_bytes(words([(101, '欢迎。'), (102, '接受任务'), (103, '猎杀蜘蛛！'), (104, '消灭10只蜘蛛\n奖励2000经验')]))

    def export(self, encoding='gb18030'):
        return export_resources(self.original, self.output, encoding)

    def assert_rejected(self, message):
        with self.assertRaisesRegex(ValueError, message): self.export()
        self.assertFalse(self.output.exists())

    def test_preserves_definition_bytes_and_full_text(self):
        before = {p.name:p.read_bytes() for p in self.local.iterdir()}
        report = self.export()
        self.assertEqual((self.output/'Data/Local/NPCDialogue.bmd').read_bytes(), self.npc)
        self.assertEqual((self.output/'Data/Local/QuestProgress.bmd').read_bytes(), self.progress)
        self.assertEqual(read_words(self.output/'Data/Local/Eng/QuestWords_eng.bmd'), [(101, '欢迎。'), (102, '接受任务'), (103, '猎杀蜘蛛！'), (104, '消灭10只蜘蛛\n奖励2000经验')])
        self.assertEqual(report['records'], dict(npc=1, progress=1, words=4))
        self.assertEqual(before, {p.name:p.read_bytes() for p in self.local.iterdir()})
        self.assertFalse((self.output/'.quest-import-incomplete').exists())

    def test_wrong_encoding_does_not_replace_characters(self):
        with self.assertRaisesRegex(ValueError, 'strict utf-8'): self.export('utf-8')
        self.assertFalse(self.output.exists())

    def test_duplicate_definition_and_word_ids_fail(self):
        (self.local/'NPCDialogue.bmd').write_bytes(self.npc * 2)
        self.assert_rejected('duplicate key')
        (self.local/'NPCDialogue.bmd').write_bytes(self.npc)
        with (self.local/'QuestWords.bmd').open('ab') as f: f.write(words([(101, '重复')]))
        self.assert_rejected('duplicate key')

    def test_truncated_definition_header_and_payload_fail(self):
        (self.local/'QuestProgress.bmd').write_bytes(self.progress[:-1])
        self.assert_rejected('truncated record')
        (self.local/'QuestProgress.bmd').write_bytes(self.progress)
        original = (self.local/'QuestWords.bmd').read_bytes()
        for raw in (original[:-1], original + b'\x00'):
            (self.local/'QuestWords.bmd').write_bytes(raw)
            self.assert_rejected('truncated')

    def test_negative_and_overlimit_lengths_fail(self):
        for n in (-1, 1025):
            (self.local/'QuestWords.bmd').write_bytes(wire(struct.pack('<ih', 101, n)))
            self.assert_rejected('invalid or truncated')

    def test_missing_text_reference_is_not_invented(self):
        (self.local/'QuestWords.bmd').write_bytes(words([(101, '欢迎。')]))
        self.assert_rejected('references are missing')

    def test_answer_result_901_is_not_a_text_reference(self):
        self.assertEqual(self.export()['nonzero_text_references'], 6)

    def test_embedded_nul_and_missing_terminator_fail(self):
        for raw in (b'a\0b\0', b'abc'):
            (self.local/'QuestWords.bmd').write_bytes(wire(struct.pack('<ih', 101, len(raw)))+wire(raw))
            self.assert_rejected('terminator or embedded')

    def test_utf8_expansion_respects_client_buffer(self):
        (self.local/'QuestWords.bmd').write_bytes(words([(101, '中' * 400)]))
        self.assert_rejected('exceeds client limit')

    def test_existing_nested_and_symlink_outputs_are_not_written(self):
        self.output.mkdir(); (self.output/'keep').write_bytes(b'keep')
        with self.assertRaises(ValueError): self.export()
        self.assertEqual((self.output/'keep').read_bytes(), b'keep')
        with self.assertRaises(ValueError): export_resources(self.original, self.original/'nested', 'gb18030')
        (self.base/'link').symlink_to(self.original, target_is_directory=True)
        with self.assertRaisesRegex(ValueError,'Symlinks'): export_resources(self.base/'link',self.base/'other','gb18030')

    def test_language_path_cannot_escape_output(self):
        with self.assertRaises(ValueError): export_resources(self.original,self.output,'gb18030','../escape')
        self.assertFalse(self.output.exists())

    def test_source_filename_case_is_resolved_once(self):
        (self.local/'QuestProgress.bmd').rename(self.local/'questprogress.BMD')
        self.assertEqual(self.export()['records']['progress'],1)

    def test_ambiguous_case_input_fails_before_writes(self):
        (self.local/'questprogress.bmd').write_bytes(self.progress)
        self.assert_rejected('ambiguous')

    def test_candidate_override_is_opt_in_and_auditable(self):
        baseline = self.base/'baseline'; (baseline/'Data/Local').mkdir(parents=True)
        (baseline/'Data/Local/QuestProgress.bmd').write_bytes(b'baseline')
        report = assemble(self.original,baseline,self.output,prefer_mumain=True,quest_encoding='gb18030')
        self.assertEqual((self.output/'Data/Local/QuestProgress.bmd').read_bytes(),self.progress)
        manifest=json.loads((self.output/'asset-manifest.json').read_text())
        row=next(r for r in manifest['files'] if r['path']=='Data/Local/Eng/QuestWords_eng.bmd')
        self.assertEqual(row['source'],'muex-quest-import')
        self.assertNotEqual(row['source_sha256'],row['sha256'])
        self.assertEqual(report['quest_import']['records']['words'],4)
        plain=self.base/'plain'
        assemble(self.original,baseline,plain,prefer_mumain=True)
        self.assertEqual((plain/'Data/Local/QuestProgress.bmd').read_bytes(),b'baseline')


if __name__ == '__main__': unittest.main()
