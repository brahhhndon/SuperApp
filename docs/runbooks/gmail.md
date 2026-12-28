# Gmail: reading confirmation emails on one label

The app can read booking and order confirmations from your Gmail (`core/mail.py`). It is off until you do the steps below. Once it's on, a Resy or OpenTable confirmation for a night you've already planned marks that night booked, at the time on the booking. Flights and stays go to Trip. Orders are read and kept, and wait for their consumer to be built.

## What the app can and can't see

- **Google has no per-label permission.** `gmail.readonly` is the smallest scope that can read a message, and it covers the whole mailbox. The limit to one label is enforced by the app's own code: it calls only `users.messages.list` with `labelIds=[your label]`, and then `users.messages.get` for the ids that call returned. It also checks that each message still carries the label. There is no search query anywhere in the code, and tests assert that no request carries one.
- **What's kept:** each message's id, the sender's address, the subject, and the few fields read from it (restaurant, date, time, party size, confirmation number; flight number and airports; order number and total). The body is kept for `MAIL_RAW_DAYS` days (default 3, 0 keeps none) so a fixed reader can re-read it, then every run clears it by age, a run that fails too. **Disconnect** clears every kept body at once (the read fields stay).
- **The token is sealed** with AES-GCM under `MAIL_TOKEN_KEY`, which lives only in `.env`. A copied `mirror.db` can't read your mail, and no nightly backup holds it.
- **Only you.** None of the Gmail routes are on the partner's allow-list, and each route refuses her on its own as well. The Gmail group in the Display menu isn't drawn for her.
- **Only from a sender Gmail vouches for.** What markup or a known sender's wording says is applied at once only when the sender is a known booking sender (Resy, OpenTable, Tock, SevenRooms, Amazon, and the airlines, hotels and booking sites in `core/mail_extract.py` `BOOKING_SENDERS`) and Gmail's own Authentication-Results header shows DKIM or DMARC passed for that domain. Anything else, a spoofed "Resy" email included, waits as a **draft** in the Display menu until you press Apply. A genuine sender that keeps landing as a draft belongs on that list.
- **The model.** When an email has no schema.org markup and isn't from Resy, OpenTable or Amazon, its text (up to 6,000 characters) goes to Claude Haiku, the personal-data model, and the call is logged on the AI log page. What Haiku reads comes back as a **draft** in the Display menu, and nothing changes until you press Apply. Set `MAIL_MODEL_FALLBACK=false` to turn this off.

## What you do

### 1. Google Cloud: same project as Calendar

1. Open console.cloud.google.com and select the project that holds the Calendar OAuth client.
2. Go to **APIs & Services > Library**, search for **Gmail API**, and click **Enable**.
3. Go to **Google Auth Platform > Data Access**, click **Add or remove scopes**, tick `https://www.googleapis.com/auth/gmail.readonly` (or paste it under "Manually add scopes"), and click **Update**, then **Save**.
4. Go to **Google Auth Platform > Clients**, open the **Web** client the app already uses, and add an **Authorized redirect URI**: your app's hostname plus `/auth/gmail/callback`, for example `https://superapp.example.com/auth/gmail/callback`. Click **Save**. It's the same host as the Calendar's `/auth/google/callback`, and the app works it out from `OAUTH_REDIRECT_URI`.

### 2. Testing or In production

Open **Google Auth Platform > Audience** and read the **Publishing status**.

- **Testing:** Google ends the Gmail connection **7 days after you connect**, every time. Each week you'd see "The Gmail connection has ended" in the Display menu and have to press Reconnect Gmail. If you stay here, set `MAIL_GOOGLE_TESTING=true` so the menu shows the date it will end.
- **In production** (recommended): click **Publish app**. Don't submit for verification. Google exempts personal use (an app used only by you, or by fewer than 100 people you know) from verification, so the paid security assessment for restricted scopes shouldn't apply. That last part is the setup research's reading of Google's policy, not something Google states outright. When you connect, you'll get Google's "Google hasn't verified this app" screen: click **Advanced**, then **Go to … (unsafe)**. You'll see it again each time you reconnect. The connection then lasts until you change your Google password, revoke the app, or leave it unused for 6 months.

The same goes for the Calendar connection. If your Calendar connection has lasted longer than a week, the project is probably already In production.

### 3. Gmail: the label and a filter

1. In Gmail, create a label named **SuperApp** (Settings > Labels > Create new label). To use another name, set `MAIL_LABEL` in step 4.
2. Create a filter that applies it. Search with this in the search box:
   `from:(resy.com OR opentable.com OR sevenrooms.com OR exploretock.com OR auto-confirm@amazon.com OR shipment-tracking@amazon.com)`
   Add your airlines and hotels as you like, for example `OR delta.com OR united.com OR marriott.com`. Then click the filter icon, **Create filter**, tick **Apply the label: SuperApp** and **Also apply filter to matching conversations** if you want the past ones read, and click **Create filter**.
3. Anything else you want read, label it by hand. Anything without the label is never read.

### 4. The server's `.env`

Make a key and turn it on. Run these from your Mac; the key is made on the server and never printed:

```bash
ssh -t root@<server> 'cd /mnt/user/appdata/super-app && k=$(openssl rand -base64 32 | tr "+/" "-_") && printf "MAIL_TOKEN_KEY=%s\nMAIL_ENABLED=true\n" "$k" >> .env && unset k && echo saved'
```

```bash
ssh root@<server> 'cd /mnt/user/appdata/super-app && docker compose up -d'
```

You can leave `MAIL_TOKEN_KEY` blank, and the app will use `MONEY_TOKEN_KEY` instead. If you later lose or change the key, only the Gmail connection is lost: press Connect Gmail again. If you stayed in Testing, also add `MAIL_GOOGLE_TESTING=true` before restarting.

### 5. Connect

On the Mac or the phone, open the app, open **Display** in the top bar, find **Gmail**, and press **Connect Gmail**. Sign in with the Gmail account that holds the label, and allow "Read your email". The page should say "Gmail connected", and the Display menu should then say "Connected as …". **Check now** runs a pass at once. After that, it runs every 15 minutes, and its runs appear on `/schedules` as `mail_sync`.

## When something's wrong

| The menu says | Do |
| --- | --- |
| Gmail isn't set up: … | Set what it names in `.env`, then `docker compose up -d` |
| The Gmail connection has ended | Press Reconnect Gmail. If it happens weekly, the project is in Testing (step 2) |
| There is no Gmail label named "SuperApp" (on /schedules) | Create the label, or set `MAIL_LABEL` to the label's exact name |
| Gmail read access was not granted | On Google's consent screen, tick the Gmail box |
| Google sent no refresh token | Remove the app at myaccount.google.com/permissions, then connect again |

To stop: press **Disconnect** (it forgets the token, and revokes it at Google when no Google Calendar is connected: Google ends every connection an account has given the app at once, so revoking Gmail would end the Calendar too. To take it off Google's side as well, remove the app at myaccount.google.com/permissions, then connect the Calendar again), and set `MAIL_ENABLED=false`.

## For the next consumer

A section registers a handler for a kind with `core.mail.register(kind, name, fn)`. The kinds are `reservation`, `flight`, `lodging` and `order`. The handler gets a `core.mail.Item` and returns `Outcome("applied" | "no_match" | "skipped", note)`. Items whose kind had no handler yet are handed to it on the first run after it's registered. `core.mail.PLANNED` lists the consumers still to build: Money (Amazon orders, work reimbursements), Recipe Box (grocery orders), and Today (the brief).
