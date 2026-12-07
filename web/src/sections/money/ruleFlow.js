import { money } from '../../shared/api.js';

/**
 * Preview which earlier purchases a shop-level category rule would move
 * (excluding the anchor purchase itself). A failed preview still allows
 * creating the rule directly, matching TransactionSheet.alwaysUse.
 */
export async function previewMerchantRule({ transactionId, category }) {
  let found;
  try {
    found = await money.post('/rules/preview', { transaction_id: transactionId, category });
  } catch {
    found = null;
  }
  const others = (found?.items || []).filter((t) => t.id !== transactionId);
  if (!others.length) return null;
  const self = others.length < found.items.length ? 1 : 0;
  return {
    ...found,
    items: others,
    would_change: (found.would_change ?? others.length) - self,
  };
}

/**
 * Save a shop-level category rule and format its moved-purchases message.
 */
export async function saveMerchantRule({ transactionId, category, only = null }) {
  const response = await money.post('/rules', {
    transaction_id: transactionId,
    category,
    ...(only ? { only: [...only, transactionId] } : {}),
  });
  const moved = response.changed > 1
    ? `, and ${response.changed - 1} earlier ${response.changed === 2 ? 'purchase' : 'purchases'} moved`
    : '';
  return { response, message: `Rule saved${moved}` };
}
