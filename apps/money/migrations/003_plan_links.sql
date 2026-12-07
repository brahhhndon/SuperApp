-- Which purchase paid for which plan: a Date Night dinner today, a trip stop
-- or a week's groceries later. Written when a purchase lands and a plan
-- finder (sorting.PLAN_LINKS, registered by the merged server) recognizes it,
-- so Date Night can say what a place really cost. One plan can take more
-- than one charge (a deposit, then the bill).
CREATE TABLE plan_links (
  plan_key       TEXT NOT NULL,
  transaction_id TEXT NOT NULL REFERENCES transactions(id) ON DELETE CASCADE,
  linked_at      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
  PRIMARY KEY (plan_key, transaction_id)
);
CREATE INDEX plan_links_by_transaction ON plan_links (transaction_id);
