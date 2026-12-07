-- Recipe photo URL (Wave C1): stored on the recipe row so recipe cards and
-- detail views can display a dish photo from its source URL or Notion.
ALTER TABLE recipes ADD COLUMN image_url TEXT NOT NULL DEFAULT '';
