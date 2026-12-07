-- Pets (2026-11-11: "I want a category of spending for Pets (e.g. vet, doggy
-- daycare, etc.)"). A top-level Spending category with three types, so the
-- vet, the day care and the food each have their own line and Pets counts as
-- one in every total (views.TOP counts a type in its parent).
--
-- Plaid has labels for two of them and sorted both into Home or Health:
-- "Pet supplies and pet food" and "Veterinary services". Those now land in
-- Pets (categories.DETAILED). Day care, boarding, walking and grooming have no
-- label of their own at the bank: a shop rule sorts them (Le Doggie Cool, say),
-- or the model, which reads the categories table.
INSERT OR IGNORE INTO categories (id, name, kind, sort, parent) VALUES ('pets', 'Pets', 'spend', 75, NULL);
INSERT OR IGNORE INTO categories (id, name, kind, sort, parent) VALUES
  ('vet',          'Vet',                          'spend', 76, 'pets'),
  ('pet_care',     'Daycare, grooming and boarding', 'spend', 77, 'pets'),
  ('pet_supplies', 'Food and supplies',            'spend', 78, 'pets');

-- What was sorted before today by the bank's label or the model moves, once:
-- the refine step (sorting.refine_subcategories) moves only within a parent,
-- and these sit in Home, Health or Other. Never one you, a rule or a plan
-- sorted: those stay exactly as they are, with their source and reason.
UPDATE transactions SET category = 'vet', updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
 WHERE pfc_detailed = 'MEDICAL_VETERINARY_SERVICES' AND removed = 0 AND kind IN ('spend', 'refund')
   AND category_source NOT IN ('you', 'rule', 'plan');
UPDATE transactions SET category = 'pet_supplies', updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
 WHERE pfc_detailed = 'GENERAL_MERCHANDISE_PET_SUPPLIES' AND removed = 0 AND kind IN ('spend', 'refund')
   AND category_source NOT IN ('you', 'rule', 'plan');
