import unittest

from branchhaul.fixtures import load_settings
from branchhaul.hauler_rotas.contracts import HaulerRotasEntry
from branchhaul.waste_intake.contracts import WasteIntakeInquiry
from branchhaul.haul_sources.service import HaulSourcesFinder


def inquiry(terms, excluded=()):
    return WasteIntakeInquiry(' '.join(terms), tuple(terms), (), (), tuple(excluded), (), {'generation': 1})


class TestTagRecall(unittest.TestCase):
    def setUp(self):
        self.finder = HaulSourcesFinder(load_settings())
        base = {
            'identifier': 'haul-x', 'title': '通用收运车', 'detail': '常规装车记录。',
            'source': '登记点1', 'district': '北区', 'category': '枝条类别甲',
            'tags': [], 'audience': ['public'], 'opens': 1780000000, 'closes': 2051193600,
            'capacity': 5, 'branch_cm': 12.0, 'fallback': 4, 'quality': 0.9, 'flags': [],
        }

    def entry(self, identifier, title, tags, detail='常规装车记录。'):
        return HaulerRotasEntry.read({
            'identifier': identifier, 'title': title, 'detail': detail,
            'source': '登记点1', 'district': '北区', 'category': '枝条类别甲',
            'tags': tags, 'audience': ['public'], 'opens': 1780000000,
            'closes': 2051193600, 'capacity': 5, 'branch_cm': 12.0,
            'fallback': 4, 'quality': 0.9, 'flags': [],
        })

    def test_green_waste_tag_participates_in_body_retrieval(self):
        # Chinese is tokenized per character; the distinctive character only
        # exists on the green-waste label, never in the title or detail.
        tagged = self.entry('haul-tag', '普通调度名', ['花枝回收'])
        plain = self.entry('haul-plain', '普通调度名', [])
        result = self.finder.search(inquiry(('花',)), (tagged, plain),
                                    {'catalog': {'generation': 1}, 'lexicon': {'generation': 1}})
        ranked = [match.haul_reference for match in result.matches]
        self.assertEqual(ranked, ['haul-tag'])

    def test_synonym_query_reaches_vehicle_known_only_by_tag(self):
        # The query characters appear nowhere in title/detail, only on the labels.
        only_tag = self.entry('haul-syn', '主干线收运', ['修枝废料', '园林养护'])
        result = self.finder.search(inquiry(('修', '废')), (only_tag,),
                                    {'catalog': {'generation': 1}, 'lexicon': {'generation': 1}})
        self.assertEqual([m.haul_reference for m in result.matches], ['haul-syn'])


class TestExclusionRanking(unittest.TestCase):
    def setUp(self):
        self.settings = load_settings()
        self.finder = HaulSourcesFinder(self.settings)

    def test_carried_exclusion_keeps_material_out_of_top_results(self):
        from branchhaul.load_acceptance.eligibility import structural_reason
        from branchhaul.load_acceptance.contracts import LoadAcceptanceDemand

        entry = HaulerRotasEntry.read({
            'identifier': 'haul-root', 'title': '枝条收运车', 'detail': '可附带树根一起清运。',
            'source': '登记点1', 'district': '北区', 'category': '枝条类别甲',
            'tags': ['枝条收运'], 'audience': ['public'], 'opens': 1780000000,
            'closes': 2051193600, 'capacity': 5, 'branch_cm': 12.0,
            'fallback': 4, 'quality': 0.9, 'flags': [],
        })
        demand = LoadAcceptanceDemand(None, None, 1, None, 'reader')
        fresh = inquiry(('枝条收运',))
        self.assertIsNone(structural_reason(entry, demand, fresh, 1780000400))
        follow = inquiry(('枝条收运',), excluded=('树根',))
        self.assertEqual(structural_reason(entry, demand, follow, 1780000400), 'excluded_phrase')

    def test_substring_exclusion_matches_inside_a_longer_phrase(self):
        from branchhaul.load_acceptance.eligibility import structural_reason
        from branchhaul.load_acceptance.contracts import LoadAcceptanceDemand

        entry = HaulerRotasEntry.read({
            'identifier': 'haul-vine', 'title': '藤蔓混装车', 'detail': '常规装车记录。',
            'source': '登记点1', 'district': '北区', 'category': '枝条类别甲',
            'tags': ['藤蔓清理'], 'audience': ['public'], 'opens': 1780000000,
            'closes': 2051193600, 'capacity': 5, 'branch_cm': 12.0,
            'fallback': 4, 'quality': 0.9, 'flags': [],
        })
        demand = LoadAcceptanceDemand(None, None, 1, None, 'reader')
        decision = inquiry(('藤蔓',), excluded=('藤蔓',))
        self.assertEqual(structural_reason(entry, demand, decision, 1780000400),
                         'excluded_phrase')
