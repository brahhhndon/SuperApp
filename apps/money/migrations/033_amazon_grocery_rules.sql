-- Amazon grocery delivery, again (2026-11-11, after the pre-deploy review). Migration 032 left alone
-- what a shop rule had sorted ("Your rule"), and the owner's rule "Amazon -> Shopping" took the
-- deliveries and tips that arrived after it: one shop key covers Amazon's retail and its delivery
-- (sorting.categorize now puts a delivery first, ahead of a shop rule). Move those, once: purchases
-- whose bank code says grocery delivery, or that are an Amazon tip, sorted by a RULE. Never one you or
-- a plan sorted. A tip is found by its name or its merchant (032 read the name only).
UPDATE transactions
   SET category = 'groceries', category_source = 'plaid',
       category_reason = CASE WHEN lower(coalesce(name, '') || ' ' || coalesce(merchant_name, '')) LIKE '%amazon tips%'
                              THEN 'A tip on a grocery delivery'
                              ELSE 'Amazon grocery delivery (your bank codes it as a grocery store)' END,
       guess = 0, updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
 WHERE removed = 0 AND kind IN ('spend', 'refund')
   AND category_source NOT IN ('you', 'plan')
   -- a SHOP rule ("Your rule"), not a "names containing" rule he typed about these very words
   AND (category_source != 'rule' OR category_reason IN ('Your rule', 'Your rule, flagged to look over'))
   AND category IS NOT 'groceries'
   AND (lower(coalesce(name, '') || ' ' || coalesce(merchant_name, '')) LIKE '%amazon tips%'
        OR (lower(coalesce(name, '') || ' ' || coalesce(merchant_name, '')) LIKE '%amazon%' AND mcc = '5411'));
