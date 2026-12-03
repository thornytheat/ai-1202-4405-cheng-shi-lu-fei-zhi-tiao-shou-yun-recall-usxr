from dataclasses import asdict
import re

from ..storage import Problem, key, many
from .contracts import WasteIntakeAlias, WasteIntakeInquiry, fold
from .phrases import compile_rules, rewrite_spans, token_values, tokenize


MODEL = re.compile(r'(?<![a-z0-9])([a-z]{1,8}-[0-9]{1,12}[a-z]?)(?![a-z0-9])')
EXCLUDE = re.compile(r'-\"([^\"]+)\"')
REFERENCE_WORDS = ('它', '那个', '其材料', '上一个', '那条', 'that', 'those')
LEGACY_POLICY = 'legacy'
CURRENT_POLICY = 'current'
SEMANTIC_POLICIES = (LEGACY_POLICY, CURRENT_POLICY)


def _scope_rules(journal, at, scope):
    """Lexicon visible to a district: scoped entries win over the global entry."""
    haul_roster_edition = journal.edition('lexicon', at=at)
    rules = {}
    for rule in haul_roster_edition.value or ():
        alias = WasteIntakeAlias(**rule)
        if alias.scope not in (scope, '*'):
            continue
        signature = token_values(alias.source)
        if signature not in rules or alias.scope == scope:
            rules[signature] = alias
    return haul_roster_edition, tuple(rules.values())


def _rewrite(raw, anchors, rules):
    tokens = tokenize(raw)
    spans = rewrite_spans(tokens, tuple(rules))
    replacements = []
    rewritten = []
    offset = 0
    for left, right, conversion_target in spans:
        if any(anchor in fold(raw[left:right]) for anchor in anchors):
            continue
        rewritten.append(raw[offset:left])
        rewritten.append(conversion_target)
        replacements.append((left, right, conversion_target))
        offset = right
    rewritten.append(raw[offset:])
    return ''.join(rewritten), tuple(replacements)


def _span_map(replacements):
    return {(left, right): target for left, right, target in replacements}


def resolve_semantics(raw, anchors, current_rules, prior_rules, prior_edition, current_edition, policy):
    """Adjudicate a colloquial term that the new district lexicon points elsewhere.

    ``legacy`` keeps the meaning the prior receipt was read under (continuity);
    ``current`` follows the new dictionary and flags the口径 change in the receipt.
    """
    normalized, current_replacements = _rewrite(raw, anchors, current_rules)
    if not prior_rules:
        return normalized, current_replacements, ()
    _, prior_replacements = _rewrite(raw, anchors, prior_rules)
    if not prior_replacements:
        return normalized, current_replacements, ()
    prior_spans = _span_map(prior_replacements)
    shifts = []
    chosen = []
    for left, right, target in current_replacements:
        previous = prior_spans.get((left, right))
        phrase = fold(raw[left:right])
        if previous is not None and previous != target:
            shifts.append({'span': [left, right], 'phrase': phrase,
                           'previous_term': previous, 'current_term': target,
                           'policy': policy,
                           'previous_edition': prior_edition.marker,
                           'current_edition': current_edition.marker})
            chosen.append((left, right, previous if policy == LEGACY_POLICY else target))
        else:
            chosen.append((left, right, target))
    if not shifts:
        return normalized, current_replacements, ()
    # Re-emit the normalized text using the adjudicated target for each span.
    rebuilt, offset = [], 0
    for left, right, target in chosen:
        rebuilt.append(raw[offset:left])
        rebuilt.append(target)
        offset = right
    rebuilt.append(raw[offset:])
    return ''.join(rebuilt), tuple(chosen), tuple(shifts)


class WasteIntakeRewriter:
    def update(self, journal, dispatch_manifest_form):
        rules = []
        dispatch_manifest_rejects = []
        for index, haul_roster_row in enumerate(many(dispatch_manifest_form.get('entries'), 'entries')):
            try:
                alias = WasteIntakeAlias.read(haul_roster_row)
                if not token_values(alias.source) or not token_values(alias.target):
                    raise Problem('unsearchable_alias', alias.source)
                rules.append(alias)
            except Problem as error:
                dispatch_manifest_rejects.append({'row': index + 1, 'reason': error.code})
        if not rules:
            raise Problem('empty_lexicon', 'no usable rules were supplied')
        shape = [asdict(item) for item in compile_rules(rules)]
        haul_roster_version = journal.append('lexicon', dispatch_manifest_form.get('expected_generation'), dispatch_manifest_form.get('effective_at'), shape)
        return {'edition': haul_roster_version.marker, 'rejected': dispatch_manifest_rejects, 'rules': len(shape)}

    def prepare(self, journal, dispatch_manifest_form, at, memory=(), carried_excluded=(),
                prior_lexicon_edition=None, semantic_policy='current'):
        raw = key(dispatch_manifest_form.get('text'), 'text', 420)
        scope = key(dispatch_manifest_form.get('scope', '*'), 'scope')
        if semantic_policy not in SEMANTIC_POLICIES:
            raise Problem('unknown_semantic_policy', semantic_policy)
        haul_roster_edition, rules = _scope_rules(journal, at, scope)
        excluded_now = tuple(sorted({fold(p) for p in EXCLUDE.findall(raw)}))
        raw = EXCLUDE.sub(lambda match: ' ' * len(match.group()), raw)
        anchors = tuple(dict.fromkeys(MODEL.findall(fold(raw))))
        prior_rules = ()
        prior_edition = None
        if prior_lexicon_edition is not None and prior_lexicon_edition != haul_roster_edition.marker:
            prior_edition = journal.edition(
                'lexicon', generation=prior_lexicon_edition['generation'])
            if prior_edition.generation:
                prior_rules = tuple(
                    alias for alias in (WasteIntakeAlias(**row) for row in prior_edition.value or ())
                    if alias.scope in (scope, '*'))
        normalized, replacements, shifts = resolve_semantics(
            raw, anchors, rules, prior_rules, prior_edition, haul_roster_edition, semantic_policy)
        terms = token_values(normalized)
        if not terms:
            raise Problem('empty_query', 'at least one searchable term is required')
        using_context = bool(memory) and any(word in fold(raw) for word in REFERENCE_WORDS)
        context = tuple(dict.fromkeys(memory))[:32] if using_context else ()
        # A follow-up keeps the prior turn's negations even when it does not repeat
        # the -"…" clause, so excluded material cannot climb back to the top.
        inherited = tuple(sorted({term for term in carried_excluded if term})) if using_context else ()
        excluded = tuple(dict.fromkeys((*inherited, *excluded_now)))
        return WasteIntakeInquiry(normalized, terms, context, anchors, excluded, replacements,
                                  haul_roster_edition.marker, using_context, inherited, shifts, semantic_policy)
