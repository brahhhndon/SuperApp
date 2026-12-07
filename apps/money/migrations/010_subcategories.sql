-- Optional subcategories (2026-11-06: "I would like to be able to
-- better classify some of the bills (rent, internet, cell phone, etc.)" and
-- "optional subcategories would be great for some of the options").
--
-- One level only: a subcategory's parent is a top-level category (parent
-- NULL), and it has its parent's kind, so Bills' types stay out of Spending
-- as Bills is. Every total that shows a top-level category counts its
-- subcategories in it (views.TOP); targets and rollover stay on the
-- top-level ones. Nothing already sorted moves here: sorting.refine_types
-- moves a purchase into a type only when the bank's own label says which,
-- and never one you, a rule or a plan sorted.
ALTER TABLE categories ADD COLUMN parent TEXT REFERENCES categories(id) ON UPDATE CASCADE ON DELETE CASCADE;

-- Sorted within the parent; screens order a parent's own sort first.
INSERT INTO categories (id, name, kind, sort, parent) VALUES
  ('rent',        'Rent',                   'bills', 201, 'bills'),
  ('utilities',   'Utilities',              'bills', 202, 'bills'),
  ('internet',    'Internet and TV',        'bills', 203, 'bills'),
  ('phone',       'Phone',                  'bills', 204, 'bills'),
  ('insurance',   'Insurance',              'bills', 205, 'bills'),
  ('loans',       'Loans',                  'bills', 206, 'bills'),
  ('taxes',       'Taxes',                  'bills', 207, 'bills'),
  ('bank_fees',   'Bank fees and interest', 'bills', 208, 'bills'),
  ('restaurants', 'Restaurants',            'spend',  11, 'eating_out'),
  ('coffee',      'Coffee',                 'spend',  12, 'eating_out'),
  ('takeout',     'Takeout and delivery',   'spend',  13, 'eating_out'),
  ('bars',        'Bars',                   'spend',  14, 'eating_out'),
  ('rideshare',   'Rideshare and taxis',    'spend',  61, 'transport'),
  ('transit',     'Transit',                'spend',  62, 'transport'),
  ('car',         'Car, gas and parking',   'spend',  63, 'transport'),
  ('gym',         'Gym',                    'spend',  81, 'health'),
  ('pharmacy',    'Pharmacy',               'spend',  82, 'health'),
  ('doctor',      'Doctor and dentist',     'spend',  83, 'health');

CREATE INDEX categories_by_parent ON categories (parent);

-- A subcategory has its parent's kind, and a parent is top-level. Checked
-- here as well as in routes.create_category, since a CHECK cannot read
-- another row.
CREATE TRIGGER categories_one_level BEFORE INSERT ON categories
WHEN NEW.parent IS NOT NULL AND (
  (SELECT parent FROM categories WHERE id = NEW.parent) IS NOT NULL
  OR (SELECT kind FROM categories WHERE id = NEW.parent) IS NOT NEW.kind)
BEGIN
  SELECT RAISE(ABORT, 'a subcategory sits under a top-level category and has its kind');
END;
