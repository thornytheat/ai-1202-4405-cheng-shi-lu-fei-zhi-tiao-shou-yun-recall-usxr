from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from branchhaul.desk import HaulDesk
from branchhaul.fixtures import load_settings, stage_initial, load_scenario
from branchhaul.storage import Problem


class ConversationTestBase(unittest.TestCase):
    policy = 'current'

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'desk.sqlite3'
        settings = load_settings() | {'semantic_shift_policy': self.policy}
        self.now = 1780000400
        self.desk = HaulDesk(self.path, settings, lambda: self.now)
        stage_initial(self.desk, load_scenario())

    def publish_catalog(self, generation, changes, effective_at, draft):
        self.desk.manage('stage', {'draft': draft, 'expected_generation': generation, 'changes': changes})
        return self.desk.manage('publish', {'draft': draft, 'effective_at': effective_at})

    def lexicon(self, entries, generation, effective_at):
        return self.desk.manage('lexicon', {'entries': entries,
                                            'expected_generation': generation,
                                            'effective_at': effective_at})


class TestExclusionFollowup(ConversationTestBase):
    def test_excluded_material_does_not_resurface_on_reference_turn(self):
        # A vehicle whose body mentions the excluded phrase but passes the domain gate.
        self.publish_catalog(1, [{
            'operation': 'upsert', 'sequence': 2, 'identifier': 'haul-rinse',
            'title': '枝条收运洗桶线', 'detail': '洗桶后继续装车，按公斤登记。',
            'source': '登记点5', 'district': '南区', 'category': '枝条类别乙',
            'tags': ['枝条收运'], 'audience': ['public'],
            'opens': 1780000000, 'closes': 2051193600, 'capacity': 6,
            'branch_cm': 12.0, 'fallback': 4, 'quality': 0.9, 'flags': [],
        }], 1780000500, 'rinse-feed')
        self.now = 1780000560
        base = {'subject': 'conv', 'amount': 5, 'limit': 4}
        first = self.desk.search(base | {'request_id': 'turn-1', 'at': 1780000550,
                                         'text': '枝条收运 -"洗"'}, 'reader')
        self.assertTrue(all(line['identifier'] != 'haul-rinse' for line in first['haul_slots']))
        self.assertIn('excluded_phrase', first['rejected'])
        # The follow-up does not restate the exclusion but points at the prior receipt.
        second = self.desk.search(base | {'request_id': 'turn-2', 'text': '那个',
                                          'from_request': 'turn-1', 'at': 1780000560}, 'reader')
        self.assertIn('洗', second['excluded_terms'])
        self.assertEqual(second['semantics']['carried_excluded'], ['洗'])
        self.assertTrue(all(line['identifier'] != 'haul-rinse' for line in second['haul_slots']))
        self.assertIn('excluded_phrase', second['rejected'])


class TestSemanticShiftFlow(ConversationTestBase):
    policy = 'legacy'

    def test_legacy_policy_keeps_old_meaning_and_records_versions(self):
        first = self.desk.search({
            'request_id': 'lex-1', 'subject': 'conv', 'text': '树枝上门',
            'at': self.now, 'amount': 5, 'limit': 4,
        }, 'reader')
        self.assertEqual(first['binding']['query_editions']['lexicon']['generation'], 1)
        # The district lexicon now points the colloquial term at a different name.
        self.lexicon([
            {'source': '树枝上门', 'target': '新叫法收运', 'priority': 20},
        ], 1, self.now + 100)
        self.now = self.now + 120
        second = self.desk.search({
            'request_id': 'lex-2', 'subject': 'conv', 'text': '树枝上门',
            'from_request': 'lex-1', 'at': self.now, 'amount': 5, 'limit': 4,
        }, 'reader')
        shifts = second['semantics']['shifts']
        self.assertEqual(len(shifts), 1)
        self.assertEqual(shifts[0]['previous_term'], '枝条收运')
        self.assertEqual(shifts[0]['current_term'], '新叫法收运')
        self.assertEqual(shifts[0]['previous_edition']['generation'], 1)
        self.assertEqual(second['binding']['query_editions']['lexicon']['generation'], 2)
        # Legacy policy keeps the old normalized wording for continuity.
        self.assertEqual(second['query']['normalized'], '枝条收运')
        self.assertEqual(second['semantics']['policy'], 'legacy')


class TestSemanticShiftCurrentFlow(ConversationTestBase):
    policy = 'current'

    def test_current_policy_uses_new_dictionary_with_notice(self):
        self.desk.search({
            'request_id': 'cur-1', 'subject': 'conv', 'text': '树枝上门',
            'at': self.now, 'amount': 5, 'limit': 4,
        }, 'reader')
        self.lexicon([
            {'source': '树枝上门', 'target': '新叫法收运', 'priority': 20},
        ], 1, self.now + 100)
        self.now = self.now + 120
        second = self.desk.search({
            'request_id': 'cur-2', 'subject': 'conv', 'text': '树枝上门',
            'from_request': 'cur-1', 'at': self.now, 'amount': 5, 'limit': 4,
        }, 'reader')
        self.assertEqual(second['query']['normalized'], '新叫法收运')
        self.assertEqual(second['semantics']['shifts'][0]['policy'], 'current')


class TestDistrictEditionBoundary(ConversationTestBase):
    def test_other_district_edition_keeps_single_receipt_on_identical_retry(self):
        query = {
            'subject': 'conv', 'text': '树枝上门', 'scope': '北区',
            'at': self.now, 'amount': 5, 'limit': 4, 'request_id': 'north-1',
        }
        north = self.desk.search(query, 'reader')
        head = north['binding']['query_editions']['lexicon']['generation']
        # A scoped edition for 南区 bumps the lexicon stream but must not move 北区.
        self.lexicon([
            {'source': '树枝上门', 'target': '南区专用叫法', 'scope': '南区', 'priority': 20},
        ], head, self.now + 100)
        # Same-number identical retry reads the issued receipt; no duplicate receipt.
        retry = self.desk.search(query, 'reader')
        self.assertEqual(retry['query']['normalized'], north['query']['normalized'])
        with self.desk.ledger.transaction() as tx:
            self.assertEqual(tx.sql.execute('SELECT COUNT(*) FROM receipts').fetchone()[0], 1)
        self.now = self.now + 120
        south = self.desk.search({
            'subject': 'conv', 'text': '树枝上门', 'scope': '南区',
            'at': self.now, 'amount': 5, 'limit': 4, 'request_id': 'south-1',
        }, 'reader')
        self.assertEqual(south['query']['normalized'], '南区专用叫法')
        # Replaying the identical scoped submission is idempotent: no new generation.
        again = self.lexicon([
            {'source': '树枝上门', 'target': '南区专用叫法', 'scope': '南区', 'priority': 20},
        ], 2, self.now - 20)
        self.assertEqual(again['edition']['generation'], 2)

    def test_failed_edition_keeps_old_version_readable_and_restore_reads_back(self):
        head = self.desk.editions()['lexicon']['head']['generation']
        # An all-invalid submission aborts before appending; the prior lexicon survives.
        with self.assertRaises(Problem) as rejected:
            self.lexicon([
                {'source': '坏行甲', 'target': '坏行甲'},
                {'source': '坏行乙', 'target': ''},
            ], head, self.now + 50)
        self.assertEqual(rejected.exception.code, 'empty_lexicon')
        self.now = self.now + 60
        answer = self.desk.search({
            'request_id': 'stable-1', 'subject': 'conv', 'text': '树枝上门',
            'at': self.now, 'amount': 5, 'limit': 4,
        }, 'reader')
        self.assertEqual(answer['query']['normalized'], '枝条收运')
        self.assertEqual(self.desk.editions()['lexicon']['head']['generation'], head)
        # Catalog restore republishes old content under a new generation, keeping cursors.
        self.now = self.now + 200
        restored = self.desk.manage('restore', {
            'target_generation': 1, 'expected_generation': 1, 'effective_at': self.now,
        })
        self.assertEqual(restored['edition']['generation'], 2)
        with self.desk.ledger.transaction() as tx:
            _, entries = self.desk.catalog.at(tx, self.now)
        self.assertEqual(sorted(item.haul_reference for item in entries),
                         ['haul-central', 'haul-north', 'haul-training', 'haul-west'])
        # The restored head is immediately usable as the base for the next edition.
        head = self.desk.editions()['catalog']['head']
        self.assertEqual(head['generation'], 2)

if __name__ == '__main__':
    unittest.main()
