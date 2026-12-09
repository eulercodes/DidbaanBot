# The Google Sheet template

[`template/DidbaanBot_Template.xlsx`](../template/DidbaanBot_Template.xlsx) is the sheet the bot is built around. It
works on its own without the bot (type in Transactions, read the Dashboard) and the bot writes to it for you.

All dates are **Jalali** `yyyy-mm-dd` text. Money is whatever unit you use (Toman in the examples); the bot never converts.

## Tabs

| Tab | Purpose | You edit it? |
|---|---|---|
| **Read Me** | Short guide, import checklist, naming rules. | no |
| **Dashboard** | KPI cards, category table, charts, bills. Everything is formulas driven by the month in `C5`. | only `C5` (the bot moves it at the start of each month) and the bills table |
| **Transactions** | One row per entry: Date, Month, Category, Sub-category, Description, Amount, Type. Dates are pre-filled. | yes, or let the bot |
| **Categories** | Top categories, sub-categories, colours and Type (Income / Expense / Debt / Savings). Feeds every dropdown and chart colour. | yes |
| **Budget Setup** | Planned monthly amount per top category. | yes |
| **Debt Tracker** | One row per debt: balance, minimum payment, rate, due day. | yes, or the bot's pay-a-debt flow |
| **Goals** | Savings goals with target and date. | yes, or the bot |
| **_Calc** | Helper table behind the charts. | no |

## Conventions the bot relies on

* **Amounts are signed.** Income is positive, expenses, debt payments and savings transfers are negative. *Net* is the
  plain sum of a month's amounts.
* **Type** (column G of Transactions) is a formula that looks up the sub-category's Type in Categories. If you type over
  it, `/fixtypes` restores it.
* **Budgets are stored negative for non-income categories.** Every comparison uses absolute values, so a budget typed
  positive also works.
* **A budget row must be named exactly like its category.** The bot still understands `Debt Payments` for `Debt`, and
  `/check` renames it, but keep the names identical.
* **Debt budget:** `Budget Setup` cell `C16` is a formula: the sum of each unpaid debt's *Min. Payment* (never more than
  its balance), so it shrinks as debts are paid. Type a number over it to use a fixed amount instead.
* **Named ranges** (13): `TxDate TxMonth TxCat TxSub TxAmt TxType CatList SubList TopCatList TypeList BudgetCat BudgetAmt
  SelMonth`. The bot grows them when it inserts rows and repairs them in `/check`.
* **Header rows are the bot's map.** It finds tables by their header labels and refuses to write if they changed.
  Rename, reorder or move headers and it stops with a message instead of writing in the wrong place.

## After importing into Google Sheets

Excel-only features do not always survive the import. Follow the checklist in the **Read Me** tab (section 6):
chart types (donut vs. bar orientation), conditional formatting rules, named ranges, freeze panes. Then run `/setup` and
`/check` from Telegram.

## Starting for real

Delete the sample rows (descriptions that begin with `Example:`): Transactions columns C to F, the three debts, the two
goals. Adjust Budget Setup to your own amounts. Add your own categories from Telegram (new category / sub-category) or
directly in the Categories tab.

## Rebuilding or changing the template

The template is a normal `.xlsx`. If you edit it with a library, check that it still keeps its charts (openpyxl drops
them); `tests/test_template.py` verifies the sheet names, the 13 named ranges, that every budget row is a category and
that no cell holds an error value.
