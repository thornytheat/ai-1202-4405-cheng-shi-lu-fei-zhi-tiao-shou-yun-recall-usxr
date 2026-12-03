from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from branchhaul.storage import HaulLedger, Problem
from branchhaul.waste_intake.service import WasteIntakeRewriter


class TestScopedLexicon(unittest.TestCase):
    def setUp(self):
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.ledger = HaulLedger(Path(home.name) / 'words.sqlite3')
        self.rewrite = WasteIntakeRewriter()

    def load(self, rules, version=0, time=10):
        with self.ledger.transaction(writing=True) as tx:
            return self.rewrite.update(tx, dict(entries=rules, expected_generation=version, effective_at=time))

    def prepare(self, text, time=20, scope='*', **kwargs):
        with self.ledger.transaction() as tx:
            return self.rewrite.prepare(tx, dict(text=text, scope=scope), time, **kwargs)

    def test_district_lexicon_does_not_leak_into_other_districts(self):
        self.load([
            {'source': '旧俗称', 'target': '通用叫法'},
            {'source': '旧俗称', 'target': '片区新叫法', 'scope': '北区'},
        ])
        self.assertEqual(self.prepare('旧俗称', scope='北区').text, '片区新叫法')
        self.assertEqual(self.prepare('旧俗称', scope='南区').text, '通用叫法')
        self.assertEqual(self.prepare('旧俗称', scope='*').text, '通用叫法')

    def test_identical_resend_of_district_edition_creates_no_new_generation(self):
        edition = self.load([{'source': '旧俗称', 'target': '片区新叫法', 'scope': '北区'}], time=10)
        resent = self.load([{'source': '旧俗称', 'target': '片区新叫法', 'scope': '北区'}],
                           version=1, time=10)
        self.assertEqual(edition['edition']['generation'], 1)
        self.assertEqual(resent['edition']['generation'], 1)
        self.assertEqual(edition['edition']['digest'], resent['edition']['digest'])
        with self.ledger.transaction() as tx:
            self.assertEqual(tx.sql.execute('SELECT COUNT(*) FROM editions').fetchone()[0], 1)

    def test_stale_resend_is_rejected_and_old_edition_still_reads(self):
        self.load([{'source': '旧俗称', 'target': '旧义叫法'}], time=10)
        self.load([{'source': '旧俗称', 'target': '新义叫法'}], version=1, time=30)
        # A retry pinned at generation 1 while the head is already 2 must be refused.
        with self.assertRaisesRegex(Problem, 'head is 2'):
            self.load([{'source': '旧俗称', 'target': '旧义叫法'}], version=1, time=40)
        self.assertEqual(self.prepare('旧俗称', time=20).text, '旧义叫法')
        self.assertEqual(self.prepare('旧俗称', time=30).text, '新义叫法')


class TestExclusionCarryover(unittest.TestCase):
    def setUp(self):
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.ledger = HaulLedger(Path(home.name) / 'words.sqlite3')
        self.rewrite = WasteIntakeRewriter()
        with self.ledger.transaction(writing=True) as tx:
            self.rewrite.update(tx, dict(
                entries=[{'source': '树枝上门', 'target': '枝条收运'}],
                expected_generation=0, effective_at=10))

    def prepare(self, text, time=20, **kwargs):
        with self.ledger.transaction() as tx:
            return self.rewrite.prepare(tx, dict(text=text), time, **kwargs)

    def test_followup_keeps_prior_exclusions_without_repeating_them(self):
        first = self.prepare('枝条收运 -"树根"')
        self.assertEqual(first.excluded, ('树根',))
        follow = self.prepare('那个 枝条收运', memory=('枝条', '收运'),
                              carried_excluded=first.excluded)
        self.assertTrue(follow.continuation)
        self.assertIn('树根', follow.excluded)
        self.assertEqual(follow.carried_excluded, ('树根',))

    def test_exclusions_without_reference_word_do_not_leak_across_turns(self):
        follow = self.prepare('枝条收运', memory=('枝条',), carried_excluded=('树根',))
        self.assertFalse(follow.continuation)
        self.assertEqual(follow.excluded, ())

    def test_new_exclusion_merges_with_inherited_ones(self):
        follow = self.prepare('那个 枝条收运 -"藤蔓"', memory=('枝条',),
                              carried_excluded=('树根',))
        self.assertEqual(follow.excluded, ('树根', '藤蔓'))


class TestSemanticShiftAdjudication(unittest.TestCase):
    def setUp(self):
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.ledger = HaulLedger(Path(home.name) / 'words.sqlite3')
        self.rewrite = WasteIntakeRewriter()
        with self.ledger.transaction(writing=True) as tx:
            first = self.rewrite.update(tx, dict(
                entries=[{'source': '旧俗称', 'target': '旧义叫法'}],
                expected_generation=0, effective_at=10))
            self.prior_marker = first['edition']
        with self.ledger.transaction(writing=True) as tx:
            current = self.rewrite.update(tx, dict(
                entries=[{'source': '旧俗称', 'target': '新义叫法'}],
                expected_generation=1, effective_at=30))
            self.current_marker = current['edition']

    def prepare(self, policy):
        with self.ledger.transaction() as tx:
            return self.rewrite.prepare(
                tx, {'text': '旧俗称'}, 40,
                prior_lexicon_edition=self.prior_marker, semantic_policy=policy)

    def test_legacy_policy_preserves_the_prior_meaning(self):
        decision = self.prepare('legacy')
        self.assertEqual(decision.text, '旧义叫法')
        shift = decision.semantic_shifts[0]
        self.assertEqual(shift['previous_term'], '旧义叫法')
        self.assertEqual(shift['current_term'], '新义叫法')
        self.assertEqual(shift['policy'], 'legacy')
        self.assertEqual(shift['previous_edition']['generation'], 1)
        self.assertEqual(shift['current_edition']['generation'], 2)

    def test_current_policy_follows_the_new_dictionary_and_flags_the_change(self):
        decision = self.prepare('current')
        self.assertEqual(decision.text, '新义叫法')
        self.assertEqual(decision.semantic_shifts[0]['policy'], 'current')

    def test_unknown_policy_is_rejected(self):
        with self.assertRaises(Problem) as raised:
            self.prepare('speculative')
        self.assertEqual(raised.exception.code, 'unknown_semantic_policy')

    def test_no_shift_when_meaning_is_unchanged(self):
        with self.ledger.transaction(writing=True) as tx:
            decision = self.rewrite.prepare(
                tx, {'text': '其他词'}, 40,
                prior_lexicon_edition=self.prior_marker, semantic_policy='legacy')
        self.assertEqual(decision.semantic_shifts, ())
