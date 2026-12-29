/**
 * One note's saves, in order. A tap on Close takes the keyboard off the note first, which starts
 * its save, so what leaves the sheet must know one is still going (web review, Dec 28 2026).
 * Asked again for the words being sent, it answers for that save; newer words go after it.
 *
 * `send(words, before)` resolves true once the server has them.
 */
export function noteSaver(first) {
  let saved = first;                 // what the server has
  let going = null;                  // { words, done } while a save is on its way
  return {
    going: () => Boolean(going),
    /** The server has these now (an Undo put them back). */
    put(words) { saved = words; },
    save(words, send) {
      if (going?.words === words) return going.done;
      const run = async () => {
        if (words === saved) return true;
        const ok = await send(words, saved);
        if (ok) saved = words;
        return ok;
      };
      const mine = { words };
      mine.done = (going ? going.done.then(run) : run()).finally(() => { if (going === mine) going = null; });
      going = mine;
      return mine.done;
    },
  };
}
