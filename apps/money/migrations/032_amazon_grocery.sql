-- Amazon grocery delivery in Groceries (2026-11-11: "we do most of our Whole
-- Foods orders through delivery now ... ~1 order per week"). The bank codes a
-- delivery as a grocery store (5411), where Amazon's retail is 5942, and the
-- driver's tip posts apart as "Amazon Tips*" (categories.grocery_delivery).
-- New purchases are sorted so from now on (sorting.categorize); this moves,
-- once, what was already sorted into Shopping by Plaid or the model. Never a
-- purchase you, a rule or a plan sorted: those stay exactly as they are.
UPDATE transactions
   SET category = 'groceries', category_source = 'plaid',
       category_reason = CASE WHEN lower(name) LIKE '%amazon tips%'
                              THEN 'A tip on a grocery delivery'
                              ELSE 'Amazon grocery delivery (your bank codes it as a grocery store)' END,
       guess = 0, updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
 WHERE removed = 0 AND kind IN ('spend', 'refund')
   AND category_source NOT IN ('you', 'rule', 'plan')
   AND (category IS NOT 'groceries')
   AND ((lower(coalesce(name, '') || ' ' || coalesce(merchant_name, '')) LIKE '%amazon%' AND mcc = '5411')
        OR lower(name) LIKE '%amazon tips%');
