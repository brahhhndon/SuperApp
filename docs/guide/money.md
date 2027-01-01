# Money

Money is SuperApp's personal-finance hub. It reads your bank accounts, credit cards, brokerages and crypto, sorts every purchase, finds what recurs, and answers the two questions most people open a finance app for: **how much can I safely spend before payday, and where did it go?**

It is **read-only by design**. Nothing in Money can move money, place a trade, pay a bill or book anything. It only looks.

The ideas are borrowed openly from the best finance apps (Monarch, Copilot, YNAB, Simplifi, Lunch Money and others), adapted to a household of one or two, and built to keep some purchases private even on your own screen.

## What it does

Money has five tabs.

### Overview

- **Safe to spend.** What is left in checking once everything due before your next paycheck is out, minus a cushion you choose. Every line of the sum is shown, so you can check it by hand: checking balance, bills and transfers due before payday, card statements due less what you've already paid, and (optionally) money set aside for yearly bills. It also finds the lowest day before payday, so "you'll be $310 short on the 9th" shows up before it happens.
- **Left to spend this month.** Money coming in, less the bills still to come, what you've spent and what your targets still hold back.
- **Pace.** This month's spending against your usual month (the average of the three before), scaled to today's date, as a line.
- **Net worth.** Every account added up, with a line over time. Open it to see any day's cash, investments and debts, for everything or split by whose accounts they are.
- **Investments.** The largest holdings at a glance. Open it for the full portfolio (see below).
- **Cards and accounts.** Each card opens a sheet with its balance against its limit, statement, due date, minimum payment, APR, interest paid this year and last, and every past statement. Each account opens its balance history.
- **Goals.** An amount and a date, funded by an account or by what you add.
- **Debts.** What you owe, with a payoff planner.
- **90-day forecast.** Projects checking day by day from bills, paychecks, card payments and your usual everyday spending. It warns when a bank hasn't answered lately, since a stale balance makes every day wrong.

### Activity

Every purchase, newest first, with search, filters (category, account, tag, private, shared, date range) and saved views ("This month" stays this month).

- **Need you.** Purchases whose category was a guess, at the top of the list. Approve one with a swipe, or go through them one at a time.
- **Select several** and give them all a category, a tag, or mark them private or not recurring, with one Undo for the whole batch.
- **Everything a search finds.** Search or filter (by a shop, a word, a tag), tap **Select**, then **Select all N**: every purchase the list finds, all its pages, at once. Move them to a category or make the shop's rule, add or take off a tag, rename the shop they share, mark them looked over, make them private (just these, or every purchase from the shop from now on), or make a rule on the words you searched ("bank names containing…", with the purchases it would move listed to untick first). Each says how many it changed and has Undo. Your search words go in the request body, never the address.
- **Open shop** (from a purchase's sheet, a row's menu, the selection bar, Top shops, or Activity filtered to one shop) opens the shop's own sheet: its name, its category rule (make, change, apply to earlier purchases, stop), tags for every purchase from it, mark all looked over, keep every purchase private, merge with another shop, its recurring payments, and its months and latest purchases. Tagging a shop there tags its purchases already here and, unless you turn off "Also tag future purchases from this shop", each new purchase from it as it arrives (a shop merged into it too). Take the tag off one purchase and it stays off. The shop's sheet lists the tags it puts on new purchases, each with Stop (the tags already on purchases stay), and so does Settings › Your changes › Splits, notes, tags and work, where a shop kept private is named only after Face ID.
- **A purchase's sheet** lets you change its category (just this one, every purchase from that shop, or every purchase whose bank name contains some words), rename the shop, split it across categories, tag it, add a note, mark it private, or say "this repeats".
- **Export** the filtered list as CSV.

### Spending

- **By category,** with optional subcategories (Bills by type: rent, utilities, internet, phone, insurance and so on).
- **Targets and rollover.** Give a category a monthly target; what's left (or overspent) can carry into next month. A target is the household's: what either of you spends counts.
- **Charts.** A category's last twelve months, top shops, the month day by day as a calendar, and a "where it went" flow chart from income to categories to what you kept.
- **Every number opens what makes it up.** Tap a category, a shop or a month and you get the purchases behind it.
- **Who paid.** Split a category by who paid, and set work expenses aside.
- **Insights.** Cash flow by month, a month in review written from the numbers (no model), and trip costs (matched by date from the Trip section or dates you type in).

### Recurring

Money runs its own detector over every account rather than relying on a bank's or Plaid's:

- It groups charges by shop, account and direction, looks for a rhythm (weekly, every two weeks, twice a month, monthly, yearly), checks the amount stays steady (or marks it variable, like a utility bill), and wants a few charges on rhythm before calling it established.
- It notices **price changes** and when a subscription **stops**.
- One shop can have several streams (a monthly membership among ordinary orders from the same store). You can mark any purchase "this repeats" yourself.
- It handles a bill **paid in parts** (rent sent as two transfers because of app limits).
- **Coming in** lists paychecks and other income on a rhythm.
- A **bills calendar** shows what's due when.

Your answers ("not a subscription", "I cancelled it") are kept across runs.

### Settings

Connections and their health, accounts and whose they are, shop rules and name rules, renamed shops, tags, private shops, Face ID, and the switches that decide what Claude may see.

- **Connecting a bank again** carries on where it left off: your history, categories, notes, tags and privacy stay, and nothing comes in twice. When Money can't tell whether it's the same bank or the same purchase, it asks.
- **A joint account you've both linked** counts once.
- **Rules say what they do.** Each rule reads "Every purchase from it goes to Groceries as it arrives · 23 sorted by it", with its conditions. Change its category, **Apply to earlier** (what it would move now, listed to untick), or **Stop**; each has Undo. Stopping a private shop's rule keeps the shop private: only its category goes.
- **Stop keeping a shop private.** Under Private purchases › Always-private shops (or Your changes › Private), once Face ID has named them, each shop has **Stop keeping private…**. You choose whether its purchases that were private only because of the shop show it again (on unless you turn it off); purchases you made private one at a time stay private. Its next purchases arrive ordinary. Undo keeps it private again. The same is offered on a private purchase's sheet when its shop is what made it private.

### Investments

From the Investments card on Overview:

- **Allocation** by type (stocks, ETFs, funds, crypto, cash), by account, and the share of your single largest holding. Stablecoins count as cash.
- **Day change** for each holding and in total.
- **Income** by month: dividends and crypto rewards.
- **Gains:** unrealized, and realized gains estimated from the activity Money has seen (first in, first out where it can, otherwise average cost, otherwise "unknown" and counted as such, never $0). Your broker's tax forms are the record; this is an estimate.
- **Tax lots and tax year:** short- and long-term sales, possible wash sales, dividends and interest, with a CSV. Retirement accounts are left out. Another estimate: go by your 1099s. It opens from the Investments sheet, from a year in Spending, and from Overview between January 1 and April 15.
- **Benchmark:** your portfolio against the S&P 500, both indexed to 100 from the first day there's data for both.
- **One holding's detail:** what you paid, when you bought and sold, how far up or down it is.

### AI helpers

- **Sorting.** Every new purchase gets a kind (spending, income, transfer between your own accounts, card payment, saving, refund) and a category. The category comes from the first of these that answers: your rules, what you chose for that shop before, a matching Date Night plan, your bank's category when it's confident, and finally Claude's guess. A guess is marked as one until you accept it. An optional setting accepts guesses you've left alone for 14 days, as one batch you can undo. A purchase you changed by hand is never re-sorted.
- **Ask Money.** Ask a question in plain words ("what did we spend on eating out since the summer?"). Claude answers from read-only tools in a fixed shape: a sentence, a few figures, a short list. It can also read your balances, Safe to spend, debts, investments and goals. A figure can open the purchases behind it, and money terms have a "?" that explains them. The answer is shown, labeled as Claude's, and never saved.
- **Subscription check.** Once a month Claude looks over your recurring payments and suggests what might be worth cancelling. Its findings are suggestions in Needs you, nothing more.

### Ties to the rest of the app

- A restaurant charge is linked to the Date Night plan it belongs to, so Date Night can show what a night cost and what a place usually costs.
- A night marked as a **surprise** in Date Night has its charges made private, including a deposit or ticket paid ahead.
- A trip's dates come from the Trip section, so Money can say what each trip cost.
- Today shows safe to spend, and says so when it starts from an old balance; Needs you shows what Money wants from you (a new subscription to confirm, a price rise, a card due, a double charge).

### Turn on notifications

New items in Needs you can reach your phone as push notifications, once each: anything due today right away, the rest together each morning. On an iPhone this works only in the app added to the Home Screen (Share, then Add to Home Screen, then open it from there). In the app, tap **Display** in the top bar, find **Alerts on this device** and tap **Turn on alerts**, then Allow. Choose which kinds come (Bills, Charges, Subscriptions, Spending pace, Bank connections, Notion sync) and your quiet hours (10pm to 8am unless you change it; alerts wait until morning, they aren't dropped). **Send a test** checks the whole chain; **Turn off** stops them on that device only. The lock screen says what kind of thing it is ("A charge went up", "Card payment due Friday") and never a shop, a person, an account or an amount. Tapping one opens the app at that item with Needs you open. Notifications only point; they never move money.

## Where the data comes from

| Source | What it provides | How it's accessed |
| --- | --- | --- |
| [Plaid](https://plaid.com) | Bank and card transactions, balances, card statements, brokerage holdings and activity | Plaid's read products only (Transactions, Liabilities, Investments, balances). Account and routing numbers and identity data are never requested. You connect each bank through Plaid's own window |
| [Coinbase](https://www.coinbase.com) | Crypto balances, holdings and history | A **view-only** API key you create in Coinbase's developer portal and paste into Settings. Money checks the key's permissions when you paste it and on every sync, and refuses a key that could trade or move funds |
| [Finnhub](https://finnhub.io) | Each stock's and fund's day change, and the S&P 500 line | Free plan. Once a day, one request per ticker symbol you hold, plus SPY. Only symbols are sent, never a quantity, value or account |
| [Anthropic (Claude)](https://www.anthropic.com) | Category guesses, Ask Money, the subscription check | A paid Claude model only, never a free tier, within an hourly budget, and every call logged. See "What the AI can and can't see" below |

**Polled, not pushed.** Plaid can call back when something changes, but that would need a public path into your server. Instead the server asks: transactions four times a day (5am, noon, 5pm and 10pm), and balances, statements, holdings and market quotes once each morning. Refresh in the app asks right away. Each time it first asks Plaid whether the bank is still signed in, since a signed-out bank can still answer "nothing new". A bank that needs you to sign in again shows up in Needs you the same day. Until you do, its last balance stays in the totals, and Money says so: under Updated, under Safe to spend when it holds your checking, and on the account. A balance is dated by when Plaid last read the bank, not by when Money last asked. A connection that no longer exists at Plaid says so, and is connected again from Settings.

**Not in Notion.** Unlike the rest of the app, Money keeps everything in its own SQLite file on your server. Transactions are machine data nobody edits by hand, and keeping finance out of Notion keeps it away from every other tool connected to your workspace.

## The privacy model, in plain words

Money assumes that the people near your screen, and the services the app talks to, shouldn't all see everything. There are three ideas.

### 1. Private purchases

Some purchases are nobody's business, even someone glancing at your phone: a gift, a surprise, anything you'd rather keep to yourself.

- **Mark any purchase private** and give it a label of your own ("Birthday present"). It still counts in every total, so your numbers stay honest, but wherever it appears it shows only your label, the amount, date, account and category. Never the shop's name, logo, website, location or your note.
- **Make it automatic.** A rule, a shop on your always-private list, or a heads-up you leave in advance ("about $300 on the card this week") makes a matching purchase private the moment it arrives, before it's ever shown.
- **Face ID to see the shop.** Revealing a private purchase's shop (or the list of always-private shops) needs Face ID, Touch ID or your device passcode, through a passkey. One check unlocks for a few minutes, held only in the page's memory. Once Face ID is set up, turning it off, adding a passkey or removing one each need a check too, so whoever picks up your phone can't simply switch it off. Wherever Face ID is asked, Money says which devices have it ("set up on: Mac, since Nov 3"): on a device without one, iOS offers only "Scan QR code", so add this device from one that has it, or remove the old one there.
- **Taking it back.** A shop kept private can stop being private (Face ID first); only the purchases that were private because of the shop show it again, and only if you say so.
- **Left out entirely** from the places that are often seen by someone else or sent somewhere: the morning brief, Needs you, the weekly check-in, the Home Screen widget, Claude, and the MCP server.
- **Hide amounts.** An eye button blurs every amount in Money on that device, and Money blurs itself whenever the app goes to the background.

This is enforced in one place on the server (a "privacy gate" that every answer passes through), and a test seeds a private purchase, calls every Money route, and fails if the shop's name shows up anywhere.

### 2. Your partner's accounts

Every account belongs to **you**, **your partner** or **both** (joint). That choice changes what happens with its data:

- **Your partner's own accounts** can be shown in Money (net worth, a shared-costs view), but their purchases are never sent to Claude for you, and in Needs you they're described by account rather than by shop. Their card's due date isn't yours to pay, so it raises no reminder. Safe to spend only counts checking that is yours or joint.
- **Joint accounts** are not sent to Claude unless you turn on "Let Claude see joint accounts" in Settings (off by default).
- **A shared-costs view** works out what one of you owes the other for shared bills like rent, and what's been settled. It's a calculation; nothing moves money.

### 3. What the AI can and can't see

Claude never reads Money's database directly. It can only call a small set of read-only tools that run on your server and return just what a question needs. By construction:

- **Never** a private purchase, the other person's own accounts, or (unless you allow it) joint ones. When your partner asks, Claude sees theirs and never yours.
- **Never** an account's number, its last digits, its name or the bank's. Accounts are described only by role ("card", "checking").
- **Balances, debts, investments and goals** only for accounts Claude may see. A total that would include any other account isn't sent at all.
- **Never** your notes, tags, split-line notes, or the names you've given shops. Claude sees the bank's own description, and only when a question needs shop names; otherwise it gets totals by category.
- **Never writes.** The tools are read-only queries. Ask Money's answers are shown and not stored; the subscription check only suggests.
- **Paid tier only.** Money's data never goes to a free model, and every call is logged with what it cost.

## Security notes

- **Bank access tokens are encrypted** at rest (AES-GCM) with a key that lives only in your `.env` (`MONEY_TOKEN_KEY`). It is not in the database and not in any backup, so a copied database holds transactions but can't be used to read anyone's bank. Lose the key and you reconnect each bank; no money is at risk.
- **Nightly backups** protect what Plaid can't give back: your categories, rules, private marks, labels, notes and tags. Bank history itself can always be re-downloaded from Plaid.
- **Search words travel in the request body**, never in the address, so a search for a private shop can't end up in an access log.
- **Passkeys need HTTPS.** A passkey belongs to one hostname, so Face ID works on the app's HTTPS address, not on a bare IP.

## Setting it up

The keys are covered in [setup.md](setup.md#money). In short:

1. Create a [Plaid](https://dashboard.plaid.com) account and copy your client id and secret into `PLAID_CLIENT_ID` and `PLAID_SECRET`. Start with `PLAID_ENV=sandbox` to try it with Plaid's fake bank, then switch to `production` for your own banks once Plaid has enabled production for your account.
2. Generate `MONEY_TOKEN_KEY` (the command is in `.env.example`) and keep a copy somewhere safe.
3. Optionally add `FINNHUB_API_KEY` (free) for day changes and the S&P 500 line, and an `ANTHROPIC_API_KEY` for sorting guesses and Ask Money.
4. Run `docker compose up -d`, open Money, and connect a bank. To check the Plaid keys without connecting anything, run `docker exec -u <PUID>:<PGID> super-app python -m apps.money.probe` (it prints settings by name and length only).
5. For Coinbase, create a view-only key in Coinbase's developer portal and paste it into Money's Settings. It is stored encrypted on the server, never in `.env`.

Without Plaid keys, Money simply shows how to connect, and every other section works as usual.
