import { city } from './api.js';

/**
 * Hand one event to the phone's calendar, as the .ics the server writes
 * (`POST /api/city/event.ics`).
 *
 * This was built in the browser, wrapped in a Blob and clicked as an
 * `<a download>`. That works on a desktop and is close to useless on a phone:
 * iOS Safari does not reliably honor `download` on a blob: URL, so the tap
 * said "downloaded" and often produced neither a file nor a calendar entry.
 *
 * A submitted form is a real navigation, so the browser handles
 * `Content-Disposition` the way it handles every other download, and iOS
 * offers to open a `text/calendar` response in Calendar. `fetch` would not
 * help: it hands back bytes and leaves you at the blob problem again.
 *
 * `_blank` so the app is not navigated away from; the browser discards the
 * tab once it has the file.
 */
export function openCalendarFile(event) {
  const form = document.createElement('form');
  form.method = 'POST';
  form.action = city.url('/event.ics');
  form.target = '_blank';
  form.rel = 'noopener';
  form.style.display = 'none';
  const fields = {
    title: event.title || '',
    date: event.date || '',
    time: event.time || '',
    venue: event.venue || '',
    address: event.address || '',
    url: event.url || '',
    description: event.description || '',
    source: event.source || '',
    lineup: Array.isArray(event.lineup) ? event.lineup.join(', ') : '',
  };
  for (const [name, value] of Object.entries(fields)) {
    const input = document.createElement('input');
    input.type = 'hidden';
    input.name = name;
    input.value = value;
    form.appendChild(input);
  }
  document.body.appendChild(form);
  form.submit();
  form.remove();
}
