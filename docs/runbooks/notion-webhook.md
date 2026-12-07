# Turning on the Notion webhook

The mirror (phase 2.2, `core/mirror.py`) already keeps itself current by asking Notion every five minutes. The webhook makes an edit in Notion reach the app within a minute instead. It is optional, and nothing breaks without it.

**Do this after the trip.** It opens one path to the internet, and setting it up mid-trip is not worth the risk.

Checked against the vendors' own pages on 2026-10-22:
- Notion: developers.notion.com/reference/webhooks and /webhooks-events-delivery
- Cloudflare: developers.cloudflare.com/cloudflare-one/policies/access (Actions) and /access-controls/policies/app-paths

## What it opens, and what guards it

`https://<your app hostname>/hooks/notion` becomes reachable without signing in. It has to be, because Notion cannot sign in to Cloudflare Access. In place of a sign-in:

- **Cloudflare:** a Bypass policy for that one path. Cloudflare says Bypass "does not enforce any Access security controls and requests are not logged", so the next two guards matter.
- **The app's own gate** exempts exactly `/hooks/notion` (`core/access.py`, `EXEMPT_PATHS`). Anything else under `/hooks/` stays gated.
- **The handler** (`core/notion_webhook.py`):
  - It refuses any delivery without a valid `X-Notion-Signature`, an HMAC-SHA256 of the body keyed with the verification token.
  - It accepts a verification token only inside a setup window you open on the server (15 minutes, closed when the token arrives), and only while none is stored. A token posted at any other time is refused with a 403 and nothing is kept, so nobody can plant theirs before you set the webhook up (review, 2026-11-14).
  - It reads at most 64 KB.
  - It does nothing but record page ids. It never writes to Notion, returns no data, and fetches nothing while answering.

`TRUSTED_NETWORKS` does not change.

## Steps

1. **Turn the mirror on first** (`docs/runbooks/mirror.md`), and check that `GET /api/mirror` lists every source with a row count.

2. **Cloudflare: bypass Access for the one path.**
   1. Go to Zero Trust → Access controls → Applications → Create new application → Self-hosted and private → Add public hostname.
   2. Use the app's hostname, with the path `hooks/notion`.
   3. Add a policy with the action **Bypass** and the selector **Everyone**.
   4. Save. Cloudflare applies the more specific path, so the rest of the hostname keeps its normal Access application and its one-month session.
   5. Test from outside your network that the app's home page still asks you to sign in.

3. **Notion: create the subscription.**
   1. Open the setup window on the server. It lasts 15 minutes and closes when Notion's token arrives:

      ```bash
      cd <app-dir> && bash scripts/notion-webhook-token.sh --expect
      ```

   2. Go to notion.so/profile/integrations (Notion's connection settings) → the SuperApp integration → **Webhooks** → **+ Create a subscription**.
   3. Set the URL to `https://<your app hostname>/hooks/notion`.
   4. Choose the page events: created, properties updated, content updated, moved, deleted, undeleted.
   5. Create it. Notion then sends the endpoint a one-time verification token, and the app stores it.

4. **Show the token on the server and paste it into Notion.** This prints the token to your own terminal and nowhere else:

   ```bash
   cd <app-dir> && bash scripts/notion-webhook-token.sh
   ```

   In Notion's Webhooks tab, click **Verify**, paste the token, and click **Verify subscription**. If the script says no token has arrived, the window may have closed: open it again with `--expect`, use **Resend token** in that dialog, and run the script again. If Notion says the token is wrong, someone else's arrived first: delete `data/notion-webhook.json`, open the window, and resend.

5. **Check that it works.** Edit any restaurant or trip stop in Notion. Within about a minute, `GET /api/mirror` should show a newer edit time for that source. A curl with no signature must get a `401`:

   ```bash
   curl -s -o /dev/null -w '%{http_code}\n' -X POST https://<your app hostname>/hooks/notion -d '{}'
   ```

## Turning it off

Delete the subscription in Notion and the Bypass application in Cloudflare. The five-minute poll carries on as before. To start again with a new token, delete `data/notion-webhook.json` on the server and open the window again with `--expect`; the app accepts only one.
