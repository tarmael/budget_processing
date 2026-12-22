# Using Budgie

## 1. Import

Download CSV files from your bank and drop them on **Import**. Budgie shows what it found before
adding anything:

- **New** will be added.
- **Already here** will be skipped.
- **To check** matches a transaction you have on date, description and amount, but with a different
  balance or account. It is left out unless you tick it.

Pick the right account for each file. Budgie guesses from the file name (`bills_03Sep.csv` goes where
the last `bills_…` file went). If it cannot tell which column is which, choose them under **Columns**
once and it remembers.

*What you have* shows the date to start your next export from. Overlapping is fine.

**Undo** removes everything one import added.

### How duplicates are recognised

By date, description and amount, so another layout or date format makes no difference. Two identical
coffees on one day are both kept: Budgie compares how many are in the file with how many you have.
The running balance, when the bank gives one, settles the rest. Transactions you delete stay deleted
when you import the same file again.

## 2. Sort

**Categories** lists everything not sorted yet, grouped by merchant. Choose **Sort** to make a rule.

Rules match approximately, so use the distinctive part of the name. `WOOLWORTHS` is good. A suburb
such as `SPRINGFIELD` is not: it matches every shop there. The form shows what a rule would change
before you save it.

To change a single transaction, open it from **Transactions**. Rules leave it alone afterwards, until
you choose *Use rules again*.

### Transfers

Rules in the **Transfers** category mark money moving between your own accounts. When both sides are
found (same amount, on the same day, or within three days in different accounts) neither counts as
income or spending. A transfer with only one side still counts, since the money left the accounts
Budgie knows about.

To leave any other category out of all totals, edit it and tick the box.

## 3. Budget

Type amounts next to what you actually spent. **Fill blanks from averages** gives you a start. A
change applies from the month shown until the next saved change, or to that month only.

The white or black marker on a bar shows where even spending would be by now.

## 4. Investigate

- **Overview**: the month, what changed, and payments larger than usual. Choose a month in the chart
  to go to it.
- **Trends**: categories by month, compared with the period before. Every amount opens its
  transactions.
- **Recurring**: subscriptions, bills and pay, with price changes and what has stopped.
- **Transactions**: search, filter, change many at once, and export what you see as CSV.

## Balances

Under **Settings**, enter the total across all your accounts at the start of a month. Budgie works out
closing balances from there. Add another later to correct any drift.
