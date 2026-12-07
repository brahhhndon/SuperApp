-- Personal finance categories v2 (roadmap X18, 2026-11-07). Two more of
-- Plaid's own fields kept on each transaction, as it sends them:
--
--   pfc_version       "v1" or "v2": which taxonomy `pfc_primary` and
--                     `pfc_detailed` are in. Money asks for v2 from now on
--                     (plaid.PFC_VERSION); a purchase stored before keeps its
--                     v1 label until Plaid modifies it, and is NULL here.
--   transaction_code  the bank's own word for the line, filled by some US
--                     banks ("late fee", "cash advance", "returned item fee",
--                     "bank charge", "purchase" ...). A fee code sorts the
--                     line as Bank fees and raises the fee alert
--                     (categories.FEE_CODES, ALERT_CODES).
--
-- Both are hidden on a private purchase (privacy.REVEALING).
ALTER TABLE transactions ADD COLUMN pfc_version TEXT;
ALTER TABLE transactions ADD COLUMN transaction_code TEXT;

-- Money read LOAN_DISBURSEMENTS as income until this change; it is a transfer
-- now (categories.KIND_BY_PRIMARY: borrowed money is not income, and v1 filed
-- the same money as TRANSFER_IN_CASH_ADVANCES_AND_LOANS, a transfer). Plaid
-- doesn't re-send what it sent, so a loan already stored as income would stay
-- income: once, here, it is put right, as sorting.repair_kinds puts a
-- purchase right, losing the income category guessed for it. Only Money's
-- own answer moves: never a kind you set (kind_source), a category you, a
-- rule or a plan chose, or a split purchase. Money arriving on a card is a
-- card payment or a refund (sorting.kind_for), never income, so none is here.
UPDATE transactions
   SET kind = 'transfer', category = NULL, category_source = 'none', category_reason = '', guess = 0
 WHERE kind = 'income' AND kind_source = 'auto'
   AND category_source NOT IN ('you', 'rule', 'plan')
   AND (pfc_primary = 'LOAN_DISBURSEMENTS' OR pfc_detailed = 'TRANSFER_IN_CASH_ADVANCES_AND_LOANS')
   AND id NOT IN (SELECT transaction_id FROM splits);
