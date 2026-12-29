import { useCallback, useEffect, useRef, useState } from 'react';
import { money } from '../../shared/api.js';
import Sheet from '../../shared/Sheet.jsx';
import Icon from '../../shared/Icon.jsx';
import { InsetChoice, InsetGroup, InsetRow, InsetSwitch } from '../../shared/InsetList.jsx';
import { noteSaver } from './noteSaver.js';
import { isPartner } from '../../shared/viewer.js';
import { useBusy } from '../../shared/useBusy.js';
import {
  accountLine, cadenceWords, isRenamed, partnerName, shortDate, txAmount, txBankText, txName, txShop, usd,
} from './lib.js';
import { faceIdMessage, useFaceId, whereWords, useRelock } from './faceid.js';
import CategoryPick from './CategoryPick.jsx';
import RulePreview from './RulePreview.jsx';
import SplitEditor from './SplitEditor.jsx';
import MergeShop from './MergeShop.jsx';
import TagPicker from './TagPicker.jsx';
import { categoryLabel, isBill } from './categories.js';
import { previewMerchantRule, saveMerchantRule } from './ruleFlow.js';

/**
 * One purchase: its category and why, a note, shared with the partner, and private,
 * and (not for a private one) every purchase from the same shop.
 *
 * Your changes save as you make them and say so with an Undo (CLAUDE.md rule
 * 7). Any purchase can make its shop's rule at once ("Always use Groceries
 * for Whole Foods"), show the rule its shop has, change it or stop it
 * (2026-11-06). Right after you change a category the sheet asks
 * how far it goes, as Copilot does: just this one, every purchase from the
 * shop, or every purchase whose bank name contains words you choose ("AMZN
 * MKTP"), with how many it finds before you make it. A private purchase is
 * offered only its shop: its bank name would be the shop it hides.
 *
 * Private (decided Nov 1): you name it ("Christmas present", "Computer parts"),
 * your recent names are a tap away, and it can show again after a date. While
 * private, the server sends only that name; "Show the shop" asks for the rest
 * behind Face ID (faceid.js), and that one answer is never kept on the device.
 * The first time, the same tap sets Face ID up.
 *
 * "This repeats" (2026-11-06): any purchase can put its shop in
 * Recurring, as often as you say and as a subscription or a bill, before the
 * detector has the two or three charges it needs; and one already there can
 * be called not recurring from here.
 *
 * Several a shop (gameplan item 15, Nov 6): Amazon Prime at $14.99 a month
 * beside ordinary Amazon orders. An order that isn't a charge of the shop's
 * stream says what the shop already has and offers "Another one from this
 * shop". Under More, the form takes an amount range (prefilled 5% either
 * side of this purchase) and how many days early or late a charge may come
 * (prefilled from the rhythm), as Copilot's recurrings do; charges outside
 * them are ordinary shopping there.
 *
 * Rename (roadmap X5; Nov 7: "the option to overwrite the name of
 * a vendor (and save for future purchases)"): type the name you want, for
 * every purchase from the shop (the default: past ones, later ones and its
 * recurring payment) or this purchase only, with Undo. The bank's text stays
 * beside it, and sorting and Claude still read only that. Never offered on a
 * private purchase: its label is the one name it has.
 *
 * Laid out as an inset grouped list (2026-11-08: "a bit complicated with all
 * of the buttons and values … Let's make this very intuitive"): the shop,
 * the amount and one quiet line of date and account, then short groups of
 * one-line rows, each its label and its value (About it; Your call; Notes
 * and tags; More). A row opens in place to change it, one at a time, and
 * nothing looks editable until it is tapped. A purchase not looked over yet
 * has one primary action under the amount: "Looks right" for a guess (the
 * same accept as Activity's Approve, with Undo), else "Mark looked over".
 * An error shows under the row it came from.
 *
 * Feedback (the owner, Nov 8: "make it clear when a button is selected
 * without being saved"): a choice shows pressed with a check; a row with a
 * change not saved yet says "Unsaved", and its Save waits for a change;
 * leaving it, or closing the sheet, asks "Discard changes?" (Keep editing,
 * Discard). A note saves itself as it always has. A tap that waits on the
 * server shows it at once: a light haptic, the button disabled and saying
 * "Saving…", then the status line with its Undo.
 *
 * A shop as a whole (2026-11-09): "Open shop" under More opens its own sheet
 * (ShopSheet.jsx, `onOpenShop`), never for a private purchase. A private
 * purchase that is private because its shop is kept private (the private
 * list, a private rule: `private_source` 'shop' or 'rule') offers "Stop
 * keeping the shop private", Face ID first, with the choice to show the
 * shop's purchases private only because of it (on unless turned off);
 * those made private one at a time stay private. With Undo. Wherever Face
 * ID is asked, the sheet says which devices have it, so a device without
 * one isn't left with iOS's "Scan QR code".
 */

const KINDS = [
  ['spend', 'Spending'], ['refund', 'Refund'], ['income', 'Income'], ['transfer', 'Between your accounts'],
  ['card_payment', 'Card payment'], ['saving', 'Saving'],
];
const CADENCES = ['weekly', 'biweekly', 'semimonthly', 'monthly', 'yearly'];
// What has the keyboard when the sheet opens at a `focus`; the repeat form
// opens once its answer comes, and takes it then.
const FOCUS_AT = {
  category: '#money-category', private: '[data-focus-private]', repeats: '#money-cadence',
  split: '.money-split-form select, .money-split-form input',
};
// The row each `focus` opens.
const FOCUS_ROWS = ['category', 'private', 'repeats', 'split'];
const NO_ERROR = { at: '', text: '' };
// What "Discard changes?" would lose, by the row that has it.
const UNSAVED_WORDS = {
  name: 'The new name isn’t saved.', private: 'Making it private isn’t saved.', repeats: 'This repeats isn’t saved.',
  category: 'The new category isn’t saved.', split: 'The split isn’t saved.', tags: 'The tag you typed isn’t added.',
};
const sentence = (words) => words.charAt(0).toUpperCase() + words.slice(1);
const cents = (n) => (Math.round(n * 100) / 100).toFixed(2);
// One stream as its sheet says it: "$14.99 every month", "about $104.09 every month".
const streamWords = (s) => `${s.variable ? `about ${usd(s.average)}` : usd(s.last_amount)} ${cadenceWords(s.cadence)}`;
// In Recurring and counted: one you said recurs, or one found steady.
export const recurs = (s) => Boolean(s) && s.status !== 'ended' && !['not_one', 'cancelled'].includes(s.answer)
  && (s.answer === 'yes' || s.status === 'established');

/* `focus`: where the sheet opens, from a row's menu, or C on a split
   (roadmap X2): 'category' (its row open, its select in hand), 'private'
   (the form to make it private, or "Make it ordinary"), 'repeats' (the
   "This repeats" form) or 'split' (the split's lines). Empty: the top, with
   a private purchase's Private row open (its one way to see the shop). */
export default function TransactionSheet({
  tx, onClose, onChanged, onRenamed, onShowShop, onOpenShop, onMerged, focus = '', inline = false, onLeaveReady = null,
}) {
  // His partner (2026-11-13): her own note beside his, each reading the other's; naming,
  // privacy and merging stay his (the server refuses them to her), so none of it is drawn.
  const partner = isPartner();
  const mine = partner ? 'partner_note' : 'note';
  const theirs = partner ? 'note' : 'partner_note';
  const [categories, setCategories] = useState([]);
  const [labels, setLabels] = useState([]);
  const [said, setSaid] = useState(null);           // { text, undo }
  // The one row open: 'name', 'category', 'kind', 'repeats', 'split',
  // 'private', 'note', 'tags', 'merge' or ''.
  const [openRow, setOpenRow] = useState(() => (FOCUS_ROWS.includes(focus) ? focus : tx?.private ? 'private' : ''));
  // A category found by typing on the closed menu, held until Enter (CategoryPick.jsx).
  const [typedCategory, setTypedCategory] = useState(null);
  // Right after a category change: how far it goes. { category, wouldChange }.
  const [ask, setAsk] = useState(null);
  // "Names containing…" while choosing the words: { pattern }; and what they find.
  const [contains, setContains] = useState(null);
  const [preview, setPreview] = useState(null);
  // A shop's rule about to move purchases already here: { category, preview }
  // while they're listed to untick (roadmap X8).
  const [rulePicks, setRulePicks] = useState(null);
  const categoryRef = useRef(null);
  const privateRef = useRef(null);
  const cadenceRef = useRef(null);
  const noteRef = useRef(null);
  const renameRef = useRef(null);
  // A fresh sheet per purchase (Activity keys it by id), so these start clean.
  const [note, setNote] = useState(tx?.[mine] || '');
  // What the note was last saved as, so leaving it twice saves it once.
  const [savedNote, setSavedNote] = useState(tx?.[mine] || '');
  const [noteSending, setNoteSending] = useState(false);
  const [noteSaves] = useState(() => noteSaver(tx?.[mine] || ''));
  // Opened at Private from a row's menu: the form is already open.
  const [privateForm, setPrivateForm] = useState(() => (focus === 'private' && tx && !tx.private
    ? { label: '', until: '' } : null)); // { label, until } while choosing
  const [shown, setShown] = useState(null);          // the unlocked purchase
  const relock = useCallback(() => setShown(null), []);
  useRelock(Boolean(shown), relock);
  // "Stop keeping the shop private", open: { ordinary } (show the shop's purchases again).
  const [stopForm, setStopForm] = useState(null);
  // Whether its shop is kept private now, as the server says ({ id, kept }): only then is Stop offered.
  const [shopKept, setShopKept] = useState({ id: null, kept: false });
  // What went wrong, and the row it belongs to ('' under the header).
  const [error, setErrorAt] = useState(NO_ERROR);
  // The rule this purchase's shop has, if any: { id, category, category_name }.
  const [rule, setRule] = useState(null);
  // Whether its shop recurs: { stream, suggested } once read.
  const [repeats, setRepeats] = useState(null);
  // While choosing: { cadence, kind, more, min, max, within, withinSet }.
  const [repeatForm, setRepeatForm] = useState(null);
  // Opened at This repeats (a row's menu): the form opens once it can.
  const [repeatAsked, setRepeatAsked] = useState(focus !== 'repeats');
  // While renaming: { name, scope } ('shop' or 'this').
  const [renameForm, setRenameForm] = useState(null);
  // Fetched as the sheet opens, so "Show the shop" goes straight to Face ID.
  const faceId = useFaceId(Boolean(tx?.private));
  // The tap waiting on the server, if any (useBusy.js).
  const { busy, run, props: busyProps } = useBusy();
  // Changes not saved yet in the split's and the tags' rows (their own state).
  const [splitDirty, setSplitDirty] = useState(false);
  const [tagsDirty, setTagsDirty] = useState(false);
  // "Discard changes?" while it asks: { then }, what to do on Discard. Over once nothing is unsaved.
  const leaving = useRef(false);
  const [confirm, setConfirm] = useState(null);
  const keepRef = useRef(null);

  useEffect(() => {
    // Every one, hidden too: the select shows the visible ones (and this
    // purchase's own), and a hidden type still names itself and its kind.
    money.get('/categories').then((r) => setCategories(r.items)).catch(() => {});
    if (!isPartner()) money.get('/labels').then((r) => setLabels(r.items)).catch(() => {});
  }, []);
  useEffect(() => {
    if (!tx?.id) return undefined;
    let live = true;
    money.get(`/transactions/${encodeURIComponent(tx.id)}/rule`)
      .then((r) => { if (live) setRule(r.rule || null); }).catch(() => {});
    return () => { live = false; };
  }, [tx?.id]);
  // Opened with C from Activity, or from a row's menu: straight there.
  useEffect(() => {
    if (focus === 'category') categoryRef.current?.focus();
    if (focus === 'private') privateRef.current?.querySelector('[data-focus-private]')?.focus();
  }, [focus]);
  const repeatOpen = Boolean(repeatForm);
  useEffect(() => {
    if (focus === 'repeats' && repeatOpen) cadenceRef.current?.focus();
  }, [focus, repeatOpen]);
  // Asked to discard: Keep editing has the keyboard (and so is in view).
  const asking = Boolean(confirm);
  useEffect(() => {
    if (asking) keepRef.current?.focus();
  }, [asking]);
  // Inline (Activity's side panel at --large) the panel is not modal: the list beside it stays
  // live. So what the Sheet did for it is done here. Activity asks `leaveFor` (handed up by
  // LeaveReady, below) before it shows another purchase, which the same "Discard changes?"
  // answers; Escape closes as the Sheet's does; and a row menu's Split takes the keyboard, as
  // the Sheet's initialFocus gave it.
  const inlineRef = useRef(null);
  useEffect(() => {
    if (inline && focus === 'split') inlineRef.current?.querySelector(FOCUS_AT.split)?.focus();
  }, [inline, focus]);
  // A row opened by a tap that is typed into: its field takes the keyboard.
  useEffect(() => {
    if (openRow === 'note') noteRef.current?.focus();
    if (openRow === 'name') renameRef.current?.focus();
  }, [openRow]);
  // What the words find, once typing pauses. In the body: they're a shop's name.
  const pattern = contains?.pattern || '';
  const askCategory = ask?.category || '';
  useEffect(() => {
    if (!tx?.id || pattern.trim().length < 3 || !askCategory) return undefined;
    let live = true;
    const t = setTimeout(() => {
      money.post('/name-rules/preview', { transaction_id: tx.id, pattern, category: askCategory })
        .then((r) => { if (live) setPreview({ pattern, ...r }); }).catch(() => {});
    }, 300);
    return () => { live = false; clearTimeout(t); };
  }, [tx?.id, pattern, askCategory]);
  const byShop = Boolean(tx?.private) && ['shop', 'rule'].includes(tx?.private_source);
  useEffect(() => {
    if (!tx?.id || !byShop) return undefined;
    let live = true;
    money.get(`/transactions/${encodeURIComponent(tx.id)}/shop-private`, { keep: false })
      .then((r) => { if (live) setShopKept({ id: tx.id, kept: Boolean(r?.kept) }); }).catch(() => {});
    return () => { live = false; };
  }, [tx?.id, byShop]);
  const outgoing = tx?.kind === 'spend' && Number(tx?.amount) > 0;
  useEffect(() => {
    if (!tx?.id || !outgoing) return undefined;
    let live = true;
    money.get(`/transactions/${encodeURIComponent(tx.id)}/repeats`)
      .then((r) => { if (live) setRepeats(r); }).catch(() => {});
    return () => { live = false; };
  }, [tx?.id, outgoing]);

  if (!tx) return <Sheet open={false} onClose={onClose} title="" titleId="money-tx-title" scope="section-money" />;

  const setError = (at, text) => setErrorAt(text ? { at, text } : NO_ERROR);
  const errorAt = (at) => (error.at === at ? error.text : '');

  const patch = async (body, undoBody, words, at = '') => {
    setError();
    try {
      const answer = await money.patch(`/transactions/${encodeURIComponent(tx.id)}`, body);
      onChanged(answer.transaction);
      setSaid(words ? { text: words, undo: undoBody } : null);
      return answer;
    } catch (err) {
      setError(at, err.message || 'Could not save that.');
      return null;
    }
  };

  const undo = async () => {
    if (!said?.undo) return;
    if (typeof said.undo === 'function') {
      setError();
      try {
        await said.undo();
        setSaid({ text: 'Undone', undo: null });
      } catch (err) {
        setError('', err.message || 'Could not undo that.');
      }
      return;
    }
    // A failed PATCH back has said why (patch sets the error); the change stands, so its Undo stays.
    if (await patch(said.undo, null, null)) setSaid({ text: 'Undone', undo: null });
  };
  // The purchase as the server has it now, after an Undo that put it back on the server.
  const readBack = async () => {
    onChanged(await money.get(`/transactions/${encodeURIComponent(tx.id)}`, { keep: false }));
  };

  // The shop as this sheet may name it: a private purchase's shop is never named.
  const shopName = tx.private ? 'this shop' : txShop(tx);
  // A type is named with its parent: "Bills › Internet and TV".
  const nameOf = (id, fallback) => (categories.some((c) => c.id === id) ? categoryLabel(id, categories) : fallback || id);

  // What is changed and not saved, by row. A note saves itself on leaving.
  const nameDirty = Boolean(renameForm) && (renameForm.name.trim() !== txName(tx) || renameForm.scope !== renameForm.start);
  const privateDirty = Boolean(privateForm) && Boolean((privateForm.label || '').trim() || privateForm.until || privateForm.always);
  const repeatDirty = Boolean(repeatForm?.touched);
  const unsavedRow = nameDirty ? 'name' : typedCategory !== null ? 'category' : privateDirty ? 'private' : repeatDirty ? 'repeats'
    : splitDirty ? 'split' : tagsDirty ? 'tags' : '';
  // Anything that would drop an unsaved change asks first.
  const guard = (then) => {
    if (unsavedRow) { setConfirm({ then }); return; }
    then();
  };

  // Saved only once the server has it: a failed save stays Unsaved and is tried again on the
  // next blur, and Undo puts the field back with the server's note (review Nov 15). One save at
  // a time, and one still going holds Close (noteSaver.js).
  const saveNote = () => {
    if (note === savedNote && !noteSaves.going()) return Promise.resolve(true);
    return noteSaves.save(note, async (typed, before) => {
      setSavedNote(typed);
      setNoteSending(true);
      const answer = await patch({ note: typed }, null, null, 'note');
      setNoteSending(false);
      if (!answer) {
        setSavedNote(before);
        return false;
      }
      setSaid({
        text: 'Note saved',
        undo: async () => {
          const back = await money.patch(`/transactions/${encodeURIComponent(tx.id)}`, { note: before });
          onChanged(back.transaction);
          setNote(before);
          noteSaves.put(before);
          setSavedNote(before);
        },
      });
      return true;
    });
  };
  const noteWaits = () => note !== savedNote || noteSaves.going();
  // The question stands only while it is true: saved (or put back) while it was up, it goes, and
  // what is still unsaved is what it says.
  const noteUnsaved = note !== savedNote || noteSending;
  if (confirm && !unsavedRow && !noteUnsaved) setConfirm(null);
  const unsavedWords = [UNSAVED_WORDS[unsavedRow], noteUnsaved && (confirm?.words || 'The note isn’t saved.')]
    .filter(Boolean).join(' ');
  // Going, with a note not saved yet: go once the server has it. It was sent as the sheet
  // closed, so one that failed was lost with nothing said (review, Dec 24 2026). A failure
  // keeps the sheet, says why, and asks before the words are dropped.
  const saveNoteThen = async (then) => {
    if (leaving.current) return;
    leaving.current = true;
    const saved = await saveNote();
    leaving.current = false;
    if (saved) then();
    else { setOpenRow('note'); setConfirm({ then, words: 'The note could not be saved.' }); }
  };

  // One row open at a time. Opening one closes the last, and what was being
  // chosen there goes (a note typed is saved, as leaving its field does).
  const reset = () => {
    setRenameForm(null);
    setRepeatForm(null);
    setPrivateForm(null);
    setTypedCategory(null);
    setAsk(null);
    setContains(null);
    setPreview(null);
    setRulePicks(null);
    setError();
  };
  const startRepeat = () => {
    const amount = Math.abs(Number(tx.amount) || 0);
    const cadence = repeats?.suggested || 'monthly';
    setRepeatForm({
      // Bills or any of its types (Rent, Phone …) is a bill.
      cadence, kind: isBill(tx.category, categories) ? 'bill' : 'subscription', more: false,
      min: cents(amount * 0.95), max: cents(amount * 1.05), within: String(repeats?.windows?.[cadence] ?? 5), withinSet: false,
    });
  };
  const closeRow = () => {
    if (openRow === 'note') saveNote();
    reset();
    setOpenRow('');
  };
  const toggle = (row) => () => guard(() => {
    if (openRow === row) { closeRow(); return; }
    if (openRow === 'note') saveNote();
    reset();
    setOpenRow(row);
    if (row === 'name') {
      const scope = tx.merchant_key ? 'shop' : 'this';
      setRenameForm({ name: txName(tx), scope, start: scope });
    }
    if (row === 'repeats' && !recurs(repeats?.stream)) startRepeat();
    if (row === 'private' && !tx.private) setPrivateForm({ label: '', until: '' });
  });
  // Closing the sheet: a note saves; anything else unsaved asks first.
  // `back`: the phone's Back (useBackCloses), whose entry is pushed again when the sheet stays.
  const requestClose = (details, back) => {
    if (unsavedRow) {
      details?.cancel?.();
      back?.cancel?.();
      setConfirm({ then: () => onClose() });
      return;
    }
    if (noteWaits()) {
      details?.cancel?.();
      back?.cancel?.();
      saveNoteThen(() => onClose());
      return;
    }
    onClose(details);
  };
  // Leaving for another purchase (inline only): the same rule as closing.
  const leaveFor = (then) => {
    if (unsavedRow) { setConfirm({ then }); return; }
    if (noteWaits()) { saveNoteThen(then); return; }
    then();
  };
  const onInlineKey = (e) => {
    if (e.key !== 'Escape' || e.defaultPrevented) return;
    e.preventDefault();
    if (confirm) setConfirm(null);
    else requestClose();
  };
  const discard = () => {
    const then = confirm?.then;
    setConfirm(null);
    reset();
    setOpenRow('');
    then?.();
  };

  const setCategory = async (id) => {
    const name = id ? nameOf(id) : 'Not sorted';
    setContains(null);
    setPreview(null);
    const answer = await patch({ category: id || null }, { category: tx.category || null }, `Moved to ${name}`, 'category');
    // Undo puts back exactly what it was (a guess stays a guess, an unsorted one is not looked
    // over), through the undo the PATCH recorded; a PATCH back made it "You chose it" (review Nov 15).
    if (answer?.undo != null) {
      setSaid({
        text: `Moved to ${name}`,
        undo: async () => {
          await money.post('/transactions/batch/undo', { undo: answer.undo });
          await readBack();
        },
      });
    }
    // Ask how far it goes, unless the shop's rule already says this.
    setAsk(answer && id && rule?.category !== id
      ? { category: id, wouldChange: answer.offer_rule?.would_change || 0 } : null);
    return Boolean(answer);
  };

  // "Looks right": the guess accepted as it stands, as Activity's Approve
  // does (POST /review/accept), with its Undo.
  // A guess already looked over ("Mark all looked over" leaves the guess) is not one Accept
  // touches (it answers accepted: 0): the guess is confirmed as a move to the same category
  // instead (POST /transactions/batch), whose Undo puts the guess back (review Nov 15).
  const looksRight = async () => {
    setError();
    const where = nameOf(tx.category, tx.category_name);
    try {
      if (!tx.looked_at) {
        const { accepted, guessed } = await money.post('/review/accept', { ids: [tx.id] });
        if (accepted) {
          onChanged({ ...tx, guess: 0, looked_at: new Date().toISOString() });
          setSaid({
            text: `Looked over, in ${where}`,
            undo: async () => {
              await money.post('/review/unaccept', { ids: [tx.id], guessed: guessed || [] });
              onChanged(tx);
            },
          });
          return;
        }
      }
      const r = await money.post('/transactions/batch', { action: 'category', ids: [tx.id], category: tx.category || null });
      if (!r?.changed) throw new Error('That didn’t change: try choosing the category instead.');
      await readBack();
      setSaid({
        text: `Kept in ${where}`,
        undo: r.undo != null ? async () => {
          await money.post('/transactions/batch/undo', { undo: r.undo });
          await readBack();
        } : null,
      });
    } catch (err) {
      setError(tx.looked_at ? 'category' : 'looked', err.message || 'Could not mark it.');
    }
  };
  // Returned, so run('looked') waits on the PATCH: as a block body it settled at once, and
  // the button never said Saving… and took a second tap (review Nov 20, L1).
  const setLooked = (on) => patch({ looked: on }, { looked: !on }, on ? 'Looked over' : 'Not looked over yet', 'looked');

  // A rule's Undo, through the record the server sent (as ShopSheet's ruleUndo): the rule as it
  // was, and what it moved. These used to say `undo: null`, so a mistaken "Always use" moved 37
  // purchases with no way back but by hand (review Nov 20, M2). The rule is read again after it.
  const ruleUndo = (record) => (record == null ? null : async () => {
    await money.post('/transactions/batch/undo', { undo: record });
    await readBack();
    const r = await money.get(`/transactions/${encodeURIComponent(tx.id)}/rule`, { keep: false }).catch(() => null);
    if (r) setRule(r.rule || null);
  });

  // `?.` throughout these handlers: the React Compiler can read a handler's
  // dependencies during render, while the ask or form is still empty
  // (Activity's Accept crashed that way, Nov 1).
  const makeNameRule = async (only = null) => {
    setError();
    const words = (contains?.pattern || '').trim();
    try {
      const r = await money.post('/name-rules', {
        transaction_id: tx.id, pattern: words, category: ask?.category, ...(only ? { only } : {}),
      });
      const moved = r.changed > 0 ? `, and ${r.changed} earlier ${r.changed === 1 ? 'purchase' : 'purchases'} moved` : '';
      setSaid({ text: `Names containing “${words}” go to ${nameOf(ask?.category)}${moved}`, undo: ruleUndo(r.undo) });
      setAsk(null);
      setContains(null);
      setPreview(null);
    } catch (err) {
      setError('category', err.message || 'Could not make the rule.');
    }
  };

  // Every purchase from this shop goes to this category, from now on (and
  // earlier ones it guessed move too; ones you chose stay). When it would
  // move any already here, they're listed first, to untick (roadmap X8).
  const alwaysUse = async (category) => {
    setError();
    const preview = await previewMerchantRule({ transactionId: tx.id, category });
    if (preview) {
      setRulePicks({ category, preview });
      return;
    }
    await makeRule(category);
  };
  // The rule's own line says what it does; this says what it moved.
  const makeRule = async (category, only = null) => {
    setError();
    setRulePicks(null);
    try {
      const { response: r, message } = await saveMerchantRule({ transactionId: tx.id, category, only });
      setRule({ id: r.id, category, category_name: nameOf(category) });
      setAsk(null);
      setContains(null);
      setSaid({ text: message, undo: ruleUndo(r.undo) });
    } catch (err) {
      setError('category', err.message || 'Could not make the rule.');
    }
  };
  const stopRule = async () => {
    setError();
    try {
      const r = await money.del(`/rules/${rule.id}`);
      setRule(null);
      setSaid({ text: `${shopName === 'this shop' ? 'This shop' : shopName} is sorted purchase by purchase again`,
        undo: ruleUndo(r?.undo) });
    } catch (err) {
      setError('category', err.message || 'Could not stop the rule.');
    }
  };

  const setKind = async (kind) => {
    if (kind !== tx.kind
      && !await patch({ kind }, { kind: tx.kind }, `Changed to ${KINDS.find(([id]) => id === kind)?.[1] || kind}`, 'kind')) return;
    closeRow();
  };

  const repeatsPath = `/transactions/${encodeURIComponent(tx.id)}/repeats`;
  // The shop's other streams on this account that count (not ended, not "not one").
  const others = (repeats?.others || []).filter(recurs);
  const repeatLine = (s) => `${cadenceWords(s.cadence)}${s.next_date ? `, next about ${shortDate(s.next_date)}` : ''}`;
  // Opened at This repeats: once whether it recurs is known (and the
  // categories, which say bill or subscription), the form opens, unless it
  // already recurs; then its "Not recurring" is what shows.
  if (!repeatAsked && repeats && categories.length) {
    setRepeatAsked(true);
    if (!recurs(repeats.stream)) startRepeat();
  }
  // A new rhythm brings its own usual window, unless you set one.
  const setCadence = (cadence) => setRepeatForm((f) => ({
    ...f, cadence, touched: true, within: f.withinSet ? f.within : String(repeats?.windows?.[cadence] ?? f.within) }));
  const markRepeats = async () => {
    setError();
    const body = { cadence: repeatForm?.cadence, kind: repeatForm?.kind };
    if (repeatForm?.more) {
      // An emptied field means the usual, not 0: Number('') is 0, which
      // made a cleared "within" a window of no days at all.
      const number = (value) => {
        const words = String(value ?? '').replace(/[$,\s]/g, '');
        return words === '' ? null : Number(words);
      };
      body.amount_min = number(repeatForm.min);
      body.amount_max = number(repeatForm.max);
      body.day_window = number(repeatForm.within);
    }
    try {
      const r = await money.post(repeatsPath, body);
      setRepeats(r);
      closeRow();
      setSaid({
        text: r.stream ? `Added to Recurring: ${repeatLine(r.stream)}` : 'Added to Recurring',
        // Puts back exactly what was there: a stream this made goes, one it
        // changed (found or yours, even one called not recurring) returns.
        undo: async () => setRepeats(await money.post(`${repeatsPath}/undo`, r.undo)),
      });
    } catch (err) {
      setError('repeats', err.message || 'Could not add it to Recurring.');
    }
  };
  const notRecurring = async () => {
    setError();
    const before = repeats?.stream;
    try {
      setRepeats(await money.del(repeatsPath));
      closeRow();
      setSaid({
        text: 'Not recurring: it leaves Recurring and the forecast',
        undo: async () => {
          await money.patch(`/recurring/${before.id}`, { answer: before.answer });
          setRepeats(await money.get(repeatsPath));
        },
      });
    } catch (err) {
      setError('repeats', err.message || 'Could not change that.');
    }
  };

  // A shop's name reaches its other purchases on screen too (Activity).
  // A work expense (work.py): still his account's, left out of Spending's own totals. His alone: she reads it.
  const flagWork = async (on) => {
    try {
      const r = await money.post('/work/flag', { ids: [tx.id], on });
      onChanged({ ...tx, work: on ? 1 : 0, work_trip_id: on ? tx.work_trip_id : null });
      setSaid({
        text: on ? 'Marked as a work expense: Spending leaves it out' : 'Not a work expense: Spending counts it',
        undo: async () => {
          await money.post('/work/undo', { undo: r.undo });
          onChanged({ ...tx, work: on ? 0 : 1, work_trip_id: tx.work_trip_id });
        },
      });
    } catch (err) {
      setError('work', err.message || 'Could not change that.');
    }
  };

  const renamedTo = (t) => (onRenamed || onChanged)(t);
  const namePath = `/transactions/${encodeURIComponent(tx.id)}/name`;
  const rename = async (name, scope) => {
    setError();
    try {
      const r = await money.post(namePath, { name, scope });
      renamedTo(r.transaction);
      closeRow();
      const now = txName(r.transaction);
      setSaid({
        text: !isRenamed(r.transaction) ? 'Back to the bank’s name'
          : scope === 'shop' ? `Every purchase from this shop is now “${now}”` : `This purchase is now “${now}”`,
        undo: async () => renamedTo((await money.post(`${namePath}/undo`, r.undo)).transaction),
      });
    } catch (err) {
      setError('name', err.message || 'Could not rename it.');
    }
  };
  // Merged: this purchase reads its new name, Activity reads its list again
  // (the other shop's purchases too), and Undo parts them.
  const reread = async () => {
    renamedTo(await money.get(`/transactions/${encodeURIComponent(tx.id)}`));
    onMerged?.();
  };
  const merged = async (r) => {
    closeRow();
    setSaid({
      text: `“${r.other}” and this shop are one now, “${r.name}”`,
      undo: async () => {
        await money.post('/shop-merges/undo', { before: r.undo });
        await reread();
      },
    });
    try {
      await reread();
    } catch {
      // The merge stands; the names catch up when Activity reads again.
    }
  };
  // Back to the bank's: the name this purchase shows by, where it comes from.
  const unrename = () => rename('', tx.own_name ? 'this' : 'shop');

  const savePrivate = async () => {
    const body = { label: (privateForm?.label || '').trim() };
    if (privateForm?.until) body.until = privateForm.until;
    const always = Boolean(privateForm?.always);
    try {
      onChanged(await money.post(`/transactions/${encodeURIComponent(tx.id)}/private`, body));
    } catch (err) {
      setError('private', err.message || 'Could not make it private.');
      return;
    }
    if (always) {
      try {
        await money.post('/private-shops', { transaction_id: tx.id, label: body.label });
      } catch (err) {
        // The purchase is private now; only the shop's list entry failed (review Nov 15).
        setPrivateForm(null);
        setError('private', `This purchase is private, but its shop isn’t on the private list: ${err.message || 'try again'}.`);
        return;
      }
    }
    setPrivateForm(null);
    setSaid({ text: always ? 'Private, and every purchase there from now on' : 'Private: only its name shows', undo: null });
  };

  // Making it ordinary shows the shop, so it takes the same Face ID.
  const makePublic = async () => {
    setError();
    try {
      const headers = await faceId.check();
      onChanged(await money.del(`/transactions/${encodeURIComponent(tx.id)}/private`, { headers }));
      setShown(null);
      closeRow();
      setSaid({ text: 'No longer private', undo: null });
    } catch (err) {
      setError('private', faceIdMessage(err));
    }
  };

  // The shop no longer kept private (POST /private-shops/stop): it shows the
  // shop, so the tap's first step is Face ID. This purchase reads itself again.
  const stopKeeping = async () => {
    setError();
    try {
      const headers = await faceId.check();
      const ordinary = stopForm?.ordinary !== false;
      const r = await money.post('/private-shops/stop', { transaction_id: tx.id, ordinary }, { headers });
      const now = await money.get(`/transactions/${encodeURIComponent(tx.id)}`, { keep: false });
      setStopForm(null);
      setShown(null);
      onChanged(now);
      const showing = r.made_ordinary === 1 ? '1 purchase shows its shop again'
        : `${r.made_ordinary} purchases show their shop again`;
      setSaid({
        text: ordinary ? `The shop isn’t kept private any more; ${showing}` : 'The shop isn’t kept private any more',
        undo: async () => {
          await money.post('/transactions/batch/undo', { undo: r.undo });
          onChanged(await money.get(`/transactions/${encodeURIComponent(tx.id)}`, { keep: false }));
        },
      });
    } catch (err) {
      setError('private', faceIdMessage(err));
    }
  };

  const unlock = async () => {
    setError();
    try {
      const headers = await faceId.check();
      setShown(await money.get(`/transactions/${encodeURIComponent(tx.id)}/unlocked`, { keep: false, headers }));
    } catch (err) {
      setError('private', faceIdMessage(err));
    }
  };

  const spending = tx.kind === 'spend' || tx.kind === 'refund';
  const fromClaude = tx.guess && tx.category_source === 'claude';
  // A guess still to confirm: Claude's or the bank's, with a category.
  const guessed = Boolean(tx.guess && tx.category);
  const fresh = spending && !tx.looked_at;
  // Hers to see only as "Private": not "Not sorted", which it is not (category_hidden, from the server).
  const categoryName = tx.category_hidden ? 'Private' : tx.category ? nameOf(tx.category, tx.category_name) : 'Not sorted';
  const kindName = KINDS.find(([id]) => id === tx.kind)?.[1] || tx.kind;
  const stream = recurs(repeats?.stream) ? repeats.stream : null;
  const noteLine = note.trim().split('\n')[0];
  const where = [shortDate(tx.authorized_date || tx.date),
    tx.account_name ? accountLine(tx.account_name, tx.account_mask, tx.account_owner) : '',
    tx.pending ? 'pending' : ''].filter(Boolean).join(' · ');

  // His private purchase, to her: an amount, a day and an account. Every control here is refused her.
  const content = partner && tx.private ? (
    <div className="money-stack money-tx-sheet">
      <div className="money-tx-head">
        <p className={`money-big${Number(tx.amount) < 0 ? ' money-in' : ''}`}>{txAmount(tx.amount)}</p>
        <p className="money-dim"><Icon name="lock" /> Private · {where}</p>
      </div>
      <p className="money-dim">Only {partnerName()} can see what this was or change it.</p>
    </div>
  ) : (
    <div className="money-stack money-tx-sheet">
      <div className="money-tx-head">
        <p className={`money-big${Number(tx.amount) < 0 ? ' money-in' : ''}`}>{txAmount(tx.amount)}</p>
        <p className="money-dim">{tx.private && <><Icon name="lock" /> Private · </>}{where}</p>
      </div>

        {fresh && (
          <div className="money-tx-primary">
            <button type="button" className="btn btn-primary" {...busyProps('looked')}
              onClick={() => run('looked', guessed ? looksRight : () => setLooked(true))}>
              {busy === 'looked' ? 'Saving…' : guessed ? 'Looks right' : 'Mark looked over'}
            </button>
            {errorAt('looked') && <p className="money-error" role="alert">{errorAt('looked')}</p>}
          </div>
        )}

        {confirm && (
          <div className="money-discard" role="alertdialog" aria-labelledby="money-discard-h" aria-describedby="money-discard-p">
            <p className="money-discard-h" id="money-discard-h">Discard changes?</p>
            <p className="money-why" id="money-discard-p">{unsavedWords}</p>
            <div className="money-actions">
              <button type="button" ref={keepRef} className="btn btn-primary" onClick={() => setConfirm(null)}>Keep editing</button>
              <button type="button" className="btn btn-danger" onClick={discard}>Discard</button>
            </div>
          </div>
        )}

        {said && (
          <p className="money-said" role="status">
            {said.text}
            {said.undo && (
              <button type="button" className="btn btn-ghost" {...busyProps('undo')} onClick={() => run('undo', undo)}>
                {busy === 'undo' ? 'Undoing…' : 'Undo'}
              </button>
            )}
          </p>
        )}
        {errorAt('') && <p className="money-error" role="alert">{errorAt('')}</p>}

        <InsetGroup title="About it">
          {!tx.private && !partner && (
            <InsetRow label="Name" value={txName(tx)} unsaved={nameDirty} open={openRow === 'name'} onToggle={toggle('name')}
              error={errorAt('name')}>
              {renameForm && (
                <form className="money-rename" aria-label="Rename"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (nameDirty) run('name', () => rename(renameForm?.name || '', renameForm?.scope));
                  }}>
                  <label htmlFor="money-rename" className="money-sr">Name</label>
                  <input id="money-rename" ref={renameRef} className="money-input" value={renameForm.name} maxLength={80}
                    autoComplete="off" autoCapitalize="words" placeholder={tx.merchant_name || tx.name}
                    onChange={(e) => setRenameForm({ ...renameForm, name: e.target.value })} />
                  {tx.merchant_key && (
                    <InsetChoice label="Rename which" value={renameForm.scope}
                      options={[['this', 'Just this one'], ['shop', `Every purchase from ${txShop(tx)}`]]}
                      onChange={(scope) => setRenameForm({ ...renameForm, scope })} />
                  )}
                  <p className="money-why">
                    {renameForm.scope === 'shop'
                      ? 'Past and future ones, and its recurring payment. Sorting still reads the bank’s text.'
                      : 'The shop keeps its name.'}
                    {isRenamed(tx) && (tx.own_name ? ' Now renamed for this purchase only.' : ' Now renamed for every purchase from this shop.')}
                  </p>
                  <div className="money-actions">
                    <button type="submit" className="btn btn-primary" disabled={!nameDirty || Boolean(busy)}
                      aria-busy={busy === 'name' || undefined}>{busy === 'name' ? 'Saving…' : 'Save'}</button>
                    <button type="button" className="btn btn-ghost" onClick={closeRow}>Cancel</button>
                    {isRenamed(tx) && (
                      <button type="button" className="btn btn-ghost" {...busyProps('unrename')} onClick={() => run('unrename', unrename)}>
                        {busy === 'unrename' ? 'Saving…' : 'Use the bank’s name'}
                      </button>
                    )}
                  </div>
                </form>
              )}
            </InsetRow>
          )}

          {/* Split (roadmap X6): its lines stand in for the category. */}
          {spending && tx.category_hidden && <InsetRow label="Category" value="Private" />}
          {spending && !tx.split && !tx.category_hidden && (
            <InsetRow label="Category" value={categoryName} tag={guessed ? 'Guess' : ''} unsaved={typedCategory !== null}
              open={openRow === 'category'} onToggle={toggle('category')} error={errorAt('category')}>
              <CategoryPick key={tx.id} ref={categoryRef} value={tx.category || ''} typed={typedCategory} onTyped={setTypedCategory}
                categories={categories} nameOf={nameOf} saving={busy === 'category'} disabled={Boolean(busy) && busy !== 'category'}
                onSave={(id) => run('category', () => setCategory(id))} />
              {tx.category_reason && (
                <p className={`money-why${fromClaude ? ' money-ai' : ''}`}>
                  {fromClaude ? 'Claude’s guess, from the shop’s name.' : tx.category_reason}
                </p>
              )}
              {guessed && !fresh && (
                <button type="button" className="btn money-quiet" {...busyProps('looked')} onClick={() => run('looked', looksRight)}>
                  {busy === 'looked' ? 'Saving…' : 'Looks right'}
                </button>
              )}
              {ask && (
                <div className="money-offer" role="group" aria-labelledby="money-ask-h">
                  <p id="money-ask-h">Use {nameOf(ask.category)} for…</p>
                  <div className="money-actions">
                    <button type="button" className="btn" onClick={() => { setAsk(null); setContains(null); }}>Just this one</button>
                    <button type="button" className="btn" {...busyProps('rule')} onClick={() => run('rule', () => alwaysUse(ask.category))}>
                      {busy === 'rule' ? 'Saving…' : (
                        <>
                          {tx.private ? 'Every purchase there' : `Every ${shopName}`}
                          {ask.wouldChange > 0 ? ` (+${ask.wouldChange} earlier)` : ''}
                        </>
                      )}
                    </button>
                    {!tx.private && !contains && !partner && (
                      <button type="button" className="btn" onClick={() => setContains({ pattern: tx.name || '' })}>
                        Names containing…
                      </button>
                    )}
                  </div>
                  {contains && (
                    <div className="money-field">
                      <label htmlFor="money-pattern" className="money-label">Bank names containing</label>
                      <input id="money-pattern" className="money-input" value={contains.pattern} maxLength={60}
                        autoComplete="off" spellCheck={false}
                        onChange={(e) => setContains({ pattern: e.target.value })} />
                      <p className="money-why" aria-live="polite">
                        {contains.pattern.trim().length < 3
                          ? 'Trim it to the part every one shares, like “AMZN MKTP”: at least 3 letters.'
                          : preview?.pattern === contains.pattern
                            ? `Finds ${preview.matches} ${preview.matches === 1 ? 'purchase' : 'purchases'} you didn’t sort by hand; ${preview.would_change} would move to ${nameOf(ask.category)}.`
                            : 'Counting…'}
                      </p>
                      {preview?.pattern === contains.pattern && preview.items?.length > 0 ? (
                        <RulePreview key={preview.pattern} preview={preview} to={nameOf(ask.category)} busy={busy === 'namerule'}
                          onSave={(only) => run('namerule', () => makeNameRule(only))} onCancel={() => { setContains(null); setPreview(null); }} />
                      ) : (
                        <div className="money-actions">
                          <button type="button" className="btn btn-primary" disabled={contains.pattern.trim().length < 3 || Boolean(busy)}
                            aria-busy={busy === 'namerule' || undefined}
                            onClick={() => run('namerule', () => makeNameRule())}>{busy === 'namerule' ? 'Saving…' : 'Make the rule'}</button>
                          <button type="button" className="btn btn-ghost" onClick={() => { setContains(null); setPreview(null); }}>Cancel</button>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
              {rulePicks && (
                <RulePreview preview={rulePicks.preview} to={nameOf(rulePicks.category)} busy={busy === 'rule'}
                  onSave={(only) => run('rule', () => makeRule(rulePicks.category, only))} onCancel={() => setRulePicks(null)} />
              )}
              {!ask && !rulePicks && (rule ? (
                <div className="money-rule">
                  <p className="money-rule-line">
                    <span>Every purchase from {shopName} goes to {nameOf(rule.category, rule.category_name)}</span>
                    <button type="button" className="btn btn-ghost" {...busyProps('stop')} onClick={() => run('stop', stopRule)}>
                      {busy === 'stop' ? 'Stopping…' : 'Stop'}
                    </button>
                  </p>
                  {tx.category && tx.category !== rule.category && (
                    <button type="button" className="btn money-quiet" {...busyProps('rule')} onClick={() => run('rule', () => alwaysUse(tx.category))}>
                      {busy === 'rule' ? 'Saving…' : `Use ${nameOf(tx.category)} for all of them`}
                    </button>
                  )}
                </div>
              ) : tx.category && (
                <button type="button" className="btn money-quiet" {...busyProps('rule')} onClick={() => run('rule', () => alwaysUse(tx.category))}>
                  {busy === 'rule' ? 'Saving…' : `Always use ${nameOf(tx.category)} for ${shopName}`}
                </button>
              ))}
            </InsetRow>
          )}

          <InsetRow label="What it is" value={kindName} open={openRow === 'kind'} onToggle={toggle('kind')} error={errorAt('kind')}>
            <div className="money-kinds" role="group" aria-label="What it is">
              {KINDS.map(([id, label]) => (
                <button key={id} type="button" className="money-kind" aria-pressed={tx.kind === id}
                  aria-busy={busy === `kind:${id}` || undefined} disabled={Boolean(busy)} onClick={() => run(`kind:${id}`, () => setKind(id))}>
                  <span>{label}</span>
                  {busy === `kind:${id}` ? <span className="money-dim">Saving…</span> : tx.kind === id && <Icon name="check" />}
                </button>
              ))}
            </div>
          </InsetRow>
        </InsetGroup>

        <InsetGroup title="Your call">
          {spending && (
            <InsetSwitch label="Looked over" checked={Boolean(tx.looked_at)} disabled={Boolean(busy)}
              onChange={(on) => run('looked', () => setLooked(on))} error={fresh ? '' : errorAt('looked')} />
          )}

          {outgoing && repeats && (
            <InsetRow label="Repeats" value={stream ? sentence(cadenceWords(stream.cadence)) : 'No'} unsaved={repeatDirty}
              open={openRow === 'repeats'}
              onToggle={toggle('repeats')} error={errorAt('repeats')}>
              <div className="money-repeats" role="group" aria-labelledby="money-repeats-h">
                <p className="money-sr" id="money-repeats-h">Repeats</p>
                {stream && (
                  <p className="money-why">{sentence(repeatLine(stream))}, in Recurring as a {stream.kind === 'bill' ? 'bill' : 'subscription'}.</p>
                )}
                {others.length > 0 && (
                  <p className="money-why">
                    {stream ? 'Also from this shop: ' : 'From this shop, already in Recurring: '}
                    {others.map(streamWords).join('; ')}.
                  </p>
                )}
                {stream ? (
                  <div className="money-actions">
                    <button type="button" className="btn" {...busyProps('repeats')} onClick={() => run('repeats', notRecurring)}>
                      {busy === 'repeats' ? 'Saving…' : 'Not recurring'}
                    </button>
                  </div>
                ) : repeatForm ? (
                  <div className="money-repeat-form">
                    {!repeats.stream && others.length > 0 && <p className="money-label">Another one from this shop</p>}
                    <label htmlFor="money-cadence" className="money-label">How often</label>
                    <select id="money-cadence" ref={cadenceRef} className="money-select" value={repeatForm.cadence}
                      onChange={(e) => setCadence(e.target.value)}>
                      {CADENCES.map((c) => <option key={c} value={c}>{sentence(cadenceWords(c))}</option>)}
                    </select>
                    <InsetChoice label="What it is" value={repeatForm.kind}
                      options={[['subscription', 'Subscription'], ['bill', 'Bill']]}
                      onChange={(kind) => setRepeatForm({ ...repeatForm, kind, touched: true })} />
                    <button type="button" className="money-more-toggle" aria-expanded={repeatForm.more}
                      aria-controls="money-repeat-more" onClick={() => setRepeatForm({ ...repeatForm, more: !repeatForm.more })}>
                      {repeatForm.more ? 'Less' : 'More'}
                    </button>
                    {repeatForm.more && (
                      <div className="money-more-filters" id="money-repeat-more">
                        <div className="money-field-pair">
                          <label className="money-field">
                            <span className="money-label">Amount from ($)</span>
                            <input className="money-input" inputMode="decimal" value={repeatForm.min} autoComplete="off"
                              onChange={(e) => setRepeatForm({ ...repeatForm, min: e.target.value, touched: true })} />
                          </label>
                          <label className="money-field">
                            <span className="money-label">Amount to ($)</span>
                            <input className="money-input" inputMode="decimal" value={repeatForm.max} autoComplete="off"
                              onChange={(e) => setRepeatForm({ ...repeatForm, max: e.target.value, touched: true })} />
                          </label>
                        </div>
                        <label className="money-field">
                          <span className="money-label">Within how many days of its date</span>
                          <input className="money-input" type="number" inputMode="numeric" min={0} step={1}
                            value={repeatForm.within}
                            onChange={(e) => setRepeatForm({ ...repeatForm, within: e.target.value, withinSet: true, touched: true })} />
                        </label>
                        <p className="money-why">A charge here outside these is ordinary shopping: it doesn’t move this on.</p>
                      </div>
                    )}
                    <div className="money-actions">
                      <button type="button" className="btn btn-primary" {...busyProps('repeats')} onClick={() => run('repeats', markRepeats)}>
                        {busy === 'repeats' ? 'Saving…' : 'Save'}
                      </button>
                      <button type="button" className="btn btn-ghost" onClick={closeRow}>Cancel</button>
                    </div>
                  </div>
                ) : (
                  <button type="button" className="btn" onClick={startRepeat}>
                    {!repeats.stream && others.length > 0 ? 'Another one from this shop' : 'This repeats'}
                  </button>
                )}
              </div>
            </InsetRow>
          )}

          {spending && (
            <SplitEditor tx={tx} categories={categories} onChanged={onChanged} onSaid={setSaid}
              open={openRow === 'split'} onToggle={toggle('split')} onDone={closeRow} onDirty={setSplitDirty}
              startOpen={focus === 'split'} />
          )}

          {spending && !isPartner() && (
            <InsetSwitch label="Work expense" checked={Boolean(tx.work)} error={errorAt('work')}
              disabled={Boolean(busy)} onChange={(on) => run('work', () => flagWork(on))} />
          )}

          {!tx.split && (
            <InsetSwitch label={`Shared with ${partnerName()}`} checked={Boolean(tx.shared)} error={errorAt('shared')}
              disabled={Boolean(busy)}
              onChange={(on) => run('shared', () => patch({ shared: on }, { shared: Boolean(tx.shared) },
                on ? `Shared with ${partnerName()}` : 'Not shared', 'shared'))} />
          )}

          {spending && Number(tx.amount) > 0 && !partner && (
            <InsetRow label="Private" value={tx.private ? 'On' : 'Off'} unsaved={privateDirty} open={openRow === 'private'}
              onToggle={toggle('private')}
              error={errorAt('private')}>
              <div className="money-private" ref={privateRef}>
                {tx.private ? (
                  <>
                    <p className="money-dim">
                      Shows as “{tx.private_label || txName(tx)}” everywhere, and is left out of the brief, Needs you and
                      Claude{tx.private_until ? `, until ${shortDate(tx.private_until)}` : ''}.
                    </p>
                    {shown ? (
                      <p className="money-shown">{shown.merchant_name || shown.name}{shown.note ? ` · ${shown.note}` : ''}</p>
                    ) : null}
                    {!shown && faceId.ready?.mode === 'setup' ? (
                      <p className="money-dim">The first time, this sets up Face ID for private purchases.</p>
                    ) : null}
                    {!shown && whereWords(faceId.ready) ? (
                      <p className="money-dim money-small">{whereWords(faceId.ready)}</p>
                    ) : null}
                    <div className="money-actions">
                      {!shown && (
                        <button type="button" className="btn" {...busyProps('unlock')} onClick={() => run('unlock', unlock)}>
                          {busy === 'unlock' ? 'Opening…' : 'Show the shop'}
                        </button>
                      )}
                      <button type="button" className="btn btn-ghost" {...busyProps('public')} onClick={() => run('public', makePublic)}
                        data-focus-private="">{busy === 'public' ? 'Saving…' : 'Make it ordinary'}</button>
                    </div>
                    {byShop && shopKept.id === tx.id && shopKept.kept && (stopForm ? (
                      <div className="money-offer" role="group" aria-labelledby="money-stop-h">
                        <p id="money-stop-h">Stop keeping the shop private?</p>
                        <label className="money-switch">
                          <input type="checkbox" role="switch" checked={stopForm.ordinary !== false}
                            onChange={(e) => setStopForm({ ordinary: e.target.checked })} />
                          <span>Also show its purchases private only because of the shop</span>
                        </label>
                        <p className="money-why">
                          Its next purchases arrive ordinary. Purchases you made private one at a time stay private.
                        </p>
                        <div className="money-actions">
                          <button type="button" className="btn btn-primary" {...busyProps('stop-private')}
                            onClick={() => run('stop-private', stopKeeping)}>
                            {busy === 'stop-private' ? 'Saving…' : 'Stop keeping it private'}
                          </button>
                          <button type="button" className="btn btn-ghost" onClick={() => setStopForm(null)}>Cancel</button>
                        </div>
                      </div>
                    ) : (
                      <p className="money-why">
                        Every purchase from this shop is kept private.{' '}
                        <button type="button" className="money-link" onClick={() => setStopForm({ ordinary: true })}>
                          Stop keeping the shop private…
                        </button>
                      </p>
                    ))}
                  </>
                ) : privateForm ? (
                  <>
                    <p className="money-dim">Hides the shop everywhere, for a surprise. It still counts in your totals.</p>
                    <label htmlFor="money-label" className="money-label">Shows as</label>
                    <input id="money-label" className="money-input" value={privateForm.label} maxLength={80} data-focus-private=""
                      placeholder="Christmas present" autoComplete="off"
                      onChange={(e) => setPrivateForm({ ...privateForm, label: e.target.value })} />
                    {labels.length > 0 && (
                      <div className="money-chips" role="group" aria-label="Recent names">
                        {labels.map((l) => (
                          <button key={l} type="button" className="money-chip" aria-pressed={privateForm.label === l}
                            onClick={() => setPrivateForm({ ...privateForm, label: l })}>{l}</button>
                        ))}
                      </div>
                    )}
                    <label htmlFor="money-until" className="money-label">Show it again after (optional)</label>
                    <input id="money-until" type="date" className="money-input" value={privateForm.until}
                      onChange={(e) => setPrivateForm({ ...privateForm, until: e.target.value })} />
                    <label className="money-switch">
                      <input type="checkbox" checked={Boolean(privateForm.always)}
                        onChange={(e) => setPrivateForm({ ...privateForm, always: e.target.checked })} />
                      <span>Every purchase there, from now on</span>
                    </label>
                    <div className="money-actions">
                      <button type="button" className="btn btn-primary" disabled={!privateDirty || Boolean(busy)}
                        aria-busy={busy === 'private' || undefined} onClick={() => run('private', savePrivate)}>
                        {busy === 'private' ? 'Saving…' : 'Keep private'}
                      </button>
                      <button type="button" className="btn btn-ghost" onClick={closeRow}>Cancel</button>
                    </div>
                  </>
                ) : (
                  <button type="button" className="btn" onClick={() => setPrivateForm({ label: '', until: '' })}>Make it private</button>
                )}
              </div>
            </InsetRow>
          )}
        </InsetGroup>

        <InsetGroup title="Notes and tags">
          <InsetRow label="Your note" value={noteLine || 'Add'} unsaved={note !== savedNote} open={openRow === 'note'} onToggle={toggle('note')}
            error={errorAt('note')}>
            <textarea id="money-note" ref={noteRef} className="money-input" rows={3} value={note} aria-label="Your note"
              placeholder={`${partnerName()} can read it too`} onChange={(e) => setNote(e.target.value)} onBlur={saveNote} />
          </InsetRow>
          {tx[theirs] && <InsetRow label={`${partnerName()}’s note`} value={tx[theirs]} wrap />}
          <TagPicker tx={tx} onSaid={setSaid} open={openRow === 'tags'} onToggle={toggle('tags')} onDirty={setTagsDirty} />
        </InsetGroup>

        <InsetGroup title="More">
          {/* The shop's own sheet: every shop-level action in one place (Nov 9). */}
          {onOpenShop && !tx.private && tx.merchant_key && (
            <InsetRow label="Open shop" value={txShop(tx)} onClick={() => guard(() => {
              // Leaving for the shop's sheet: a note typed here is saved first, as closing does.
              const go = () => onOpenShop({ key: tx.merchant_key, name: txShop(tx) });
              if (noteWaits()) saveNoteThen(go); else go();
            })} />
          )}
          {onShowShop && !tx.private && tx.merchant_key && (
            <InsetRow label={`Every purchase from ${txShop(tx)}`} onClick={() => onShowShop(tx.merchant_key, txShop(tx))} />
          )}
          {!tx.private && tx.merchant_key && !partner && (
            <InsetRow label="Merge with…" open={openRow === 'merge'} onToggle={toggle('merge')}>
              <MergeShop shopKey={tx.merchant_key} name={txShop(tx)} onMerged={merged} onCancel={closeRow} />
            </InsetRow>
          )}
          {!tx.private && <InsetRow label="Bank’s text" value={txBankText(tx)} wrap />}
        </InsetGroup>
    </div>
  );

  if (inline) {
    return (
      // Escape from anywhere in it closes, as the Sheet's does; the keys belong to its controls.
      // eslint-disable-next-line jsx-a11y/no-static-element-interactions
      <div className="money-tx-inspector" ref={inlineRef} onKeyDown={onInlineKey}>
        {onLeaveReady && <LeaveReady onReady={onLeaveReady} leave={leaveFor} />}
        <header className="money-tx-inspector-head">
          <h2 className="money-h2" id="money-tx-title">{txName(tx)}</h2>
          <button type="button" className="btn btn-icon btn-ghost" aria-label="Close purchase"
            onClick={() => requestClose()}>
            ✕
          </button>
        </header>
        {content}
      </div>
    );
  }

  return (
    <Sheet open={Boolean(tx)} onClose={requestClose} title={txName(tx)} titleId="money-tx-title" scope="section-money"
      closeLabel="Close purchase" initialFocus={focus ? () => document.querySelector(FOCUS_AT[focus]) || true : undefined}>
      {content}
    </Sheet>
  );
}

/* Hands the inline panel's leave check up to Activity after each render, and takes it back
   when the panel goes. A component of its own so the check can be the panel's latest. */
function LeaveReady({ onReady, leave }) {
  useEffect(() => {
    onReady(leave);
    return () => onReady(null);
  }, [onReady, leave]);
  return null;
}
