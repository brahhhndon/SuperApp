# The partner's own Google Calendar: her drop alarms

You decided on 2026-11-14: "Let her sync to her own calendar, not mine". The partner can connect her own Google Calendar from her Alarms panel in Date Night. Her drops then go on it as calendar alarms. Her drops are her stars plus the planned nights she can see, and never a surprise. Your calendar and its `token.json` are not touched.

## What's kept apart

- **Two tokens.** Yours is `token.json`, used by the calendar sync, holds and your alarms, unchanged. Hers is one row in `dining.db` (`partner_calendar_account`), with the refresh token AES-GCM sealed under `MAIL_TOKEN_KEY`, or `MONEY_TOKEN_KEY` if that's blank. The seal is bound to her row, so a copied database or backup can't write to her calendar.
- **One scope.** Her consent asks for `calendar.events` only: no calendar list, no Gmail, and `include_granted_scopes` is off. Events go on her **primary** calendar, marked **private**, with the same reminders as yours.
- **Two ledgers.** Your alarms are `drop_alarms`, and hers are `partner_drop_alarms`. Each sync creates, updates and deletes against its own ledger only, so nothing of yours goes on her calendar, and nothing of hers on yours.
- **Never your account.** If the Google account she connects with is one of your addresses (`CF_ACCESS_ALLOWED_EMAILS`), the app refuses it and drops the token, without revoking it: that would end your own Calendar and Gmail connections. This catches a tap on the wrong account on a shared device.
- **Surprises.** Her drops never chase a surprise's night: to her it is a busy evening, left out of every drop of hers alike. Her own star on the surprise's restaurant keeps its drops exactly as before (Nov 15: a restaurant vanishing from her calendar the day you planned a surprise there was the tell). Planning a night or changing her star re-syncs her calendar a few seconds later. Her calendar also syncs on its own schedule (`SYNC_INTERVAL_HOURS`), whether or not your token is there.
- **Routes.** `/auth/my-calendar/start` and `/auth/my-calendar/callback` (her consent, with its own state and PKCE verifier), `GET /api/dining/alarms/calendar` and `POST /api/dining/alarms/calendar/disconnect`. They're on her allow-list (`core/access.py`), and each refuses you.

## What you do

### 1. Google Cloud: same project and Web client as your Calendar

1. Open console.cloud.google.com and select the project that holds the Calendar OAuth client. The Calendar API and the `calendar.events` scope are already there for your own connection.
2. Go to **Google Auth Platform > Clients**, open the **Web** client the app already uses, and under **Authorized redirect URIs** click **Add URI**. Enter your app's hostname plus `/auth/my-calendar/callback`, for example `https://superapp.example.com/auth/my-calendar/callback`. It's the same host as `/auth/google/callback`, and the app works it out from `OAUTH_REDIRECT_URI`. Click **Save**.
3. Open **Google Auth Platform > Audience** and read the **Publishing status**:
   - **Testing:** under **Test users**, click **Add users**, enter **the partner's Google address** (the one she'll connect with), and click **Save**. Without that, Google blocks her with "Access blocked: … has not completed the Google verification process". In Testing, Google also ends her connection **7 days after she connects**, and her panel then offers **Reconnect my Google Calendar**. If `MAIL_GOOGLE_TESTING=true` is set, her panel shows the date it will end.
   - **In production:** nothing extra to do. She'll see Google's "Google hasn't verified this app" screen when she connects. She clicks **Advanced**, then **Go to … (unsafe)**. The connection then lasts until she revokes it or changes her password.

### 2. The server's `.env`

Nothing new is needed if `MAIL_TOKEN_KEY` or `MONEY_TOKEN_KEY` is already set (Money's bank logins use `MONEY_TOKEN_KEY`). Leave `PARTNER_CALENDAR_REDIRECT_URI` unset unless the redirect URI from step 1 is on a different host from `OAUTH_REDIRECT_URI`.

Deploy as usual:

```bash
cd <app-dir> && git pull && GIT_COMMIT=$(git rev-parse --short HEAD) docker compose up -d --build && bash scripts/verify-deploy.sh
```

### 3. She connects

The partner opens Date Night on her phone, then the **Drop alarms** panel, and presses **Connect my Google Calendar**. She signs in with her own Google account and allows "View and edit events on all your calendars". The page should say "Calendar connected", and her alarms are written at once. After that, her panel offers **Sync alarms** and **Disconnect**.

**Disconnect** takes her alarms off her calendar, revokes the token at Google and forgets it here.

## When something's wrong

| She sees | Do |
| --- | --- |
| Connecting your own calendar is not set up on the server yet | Check `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `OAUTH_REDIRECT_URI` and the token key in `.env`, then `docker compose up -d` |
| Google: `redirect_uri_mismatch` | Step 1.2: the URI must match exactly, `https` included |
| Access blocked / has not completed verification | Step 1.3: add her address as a test user, or publish the app |
| Google ended the connection to your calendar | She presses Reconnect my Google Calendar. If it happens weekly, the project is in Testing |
| That Google account is the owner's | She signs out of your Google account on that device and connects with hers |
| Google didn't say which account this is | Her main Google calendar was renamed (the app reads its name to tell her account from yours): she names it back to her address and connects again |
| The server needs CF_ACCESS_ALLOWED_EMAILS to tell your account from the owner's | Set your address in `CF_ACCESS_ALLOWED_EMAILS`, then `docker compose up -d` |
| Google sent no refresh token | She removes the app at myaccount.google.com/permissions, then connects again |
