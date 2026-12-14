"""What a new workspace starts with: a category tree and one budget row per category (amounts start at 0).

The personal tree is the one the old Google Sheet template shipped with. Couples and families add a few shared-life
sub-categories; businesses get their own tree. Every list is (category, colour, type, [sub-categories]).
"""
from __future__ import annotations

PERSONAL = [
    ("Income", "2E5EAA", "Income", ["Salary", "Freelance / Side Hustle", "Investments / Dividends", "Capital Gains",
                                    "Rental Income", "Bonuses & Commission", "Tax Refund", "Gifts & Allowance",
                                    "Grants & Scholarships", "Other Income"]),
    ("Housing", "4A6FA5", "Expense", ["Rent / Mortgage", "Property Tax", "HOA / Condo Fees",
                                      "Utilities (Electric/Gas/Water)", "Internet & Cable", "Phone / Mobile",
                                      "Home Maintenance & Repairs", "Home Insurance"]),
    ("Food", "5B9C6E", "Expense", ["Groceries", "Restaurants & Dining Out", "Coffee Shops & Cafes",
                                   "Fast Food & Takeout", "Bar & Nightlife", "Alcohol & Liquor"]),
    ("Transport", "E08E45", "Expense", ["Fuel / Gas", "Public Transit & Commute", "Rideshare & Taxis",
                                        "Car Maintenance & Repairs", "Auto Insurance", "Parking & Tolls",
                                        "Vehicle Registration / Taxes"]),
    ("Health", "C86B85", "Expense", ["Medical & Doctor", "Health & Dental Insurance", "Pharmacy & Medications",
                                     "Vision & Eyewear", "Fitness & Gym Memberships", "Mental Health & Therapy",
                                     "Personal Hygiene & Care"]),
    ("Entertainment", "9B7EBD", "Expense", ["Subscriptions & Streaming", "Hobbies & Leisure",
                                            "Movies, Theater & Shows", "Concerts & Events", "Books, Games & Media",
                                            "Vacation & Travel"]),
    ("Shopping", "D4A24C", "Expense", ["Clothing & Apparel", "Household Supplies", "Electronics & Software",
                                       "Furniture & Decor", "Out and Fun / Recreation", "Beauty & Cosmetics"]),
    ("Personal Care", "E67A7A", "Expense", ["Haircut & Salon", "Spa & Wellness"]),
    ("Education", "835252", "Expense", ["Tuition & University Fees", "Books & Course Supplies",
                                        "Courses & Certifications"]),
    ("Family & Pets", "4E9F3D", "Expense", ["Childcare & Daycare", "School Activities & Supplies",
                                            "Pet Food & Supplies", "Veterinary & Pet Care", "Gifts & Celebrations"]),
    ("Debt", "7B4FBF", "Debt", ["Credit Card Payment", "Student Loans", "Personal Loan Payment", "Auto Loan Payment",
                                "Buy Now Pay Later (BNPL)"]),
    ("Savings", "1E9E8A", "Savings", ["Emergency Fund", "Retirement (401k / IRA)", "Brokerage & Stocks",
                                      "High-Yield Savings", "Sinking Funds / Goal Savings", "Crypto Investments"]),
    ("Other", "6B7280", "Expense", ["Miscellaneous", "Bank Fees & Interest", "Taxes & Government Fees",
                                    "Charitable Donations"]),
]

BUSINESS = [
    ("Income", "2E5EAA", "Income", ["Sales Revenue", "Service Revenue", "Subscriptions & Retainers",
                                    "Interest Income", "Grants & Subsidies", "Other Income"]),
    ("Cost of Goods", "4A6FA5", "Expense", ["Materials & Inventory", "Direct Labor", "Shipping & Freight",
                                            "Packaging", "Supplier Fees"]),
    ("Payroll", "5B9C6E", "Expense", ["Salaries & Wages", "Contractors & Freelancers", "Benefits & Insurance",
                                      "Payroll Taxes", "Training"]),
    ("Operations", "E08E45", "Expense", ["Rent & Utilities", "Internet & Phone", "Software & Subscriptions",
                                         "Office Supplies", "Equipment", "Maintenance & Repairs", "Insurance"]),
    ("Marketing", "9B7EBD", "Expense", ["Advertising", "Promotions & Discounts", "Events & Sponsorships",
                                        "Website & Content"]),
    ("Travel", "D4A24C", "Expense", ["Transport", "Lodging", "Meals & Entertainment"]),
    ("Professional", "C86B85", "Expense", ["Accounting & Legal", "Consulting", "Licenses & Permits"]),
    ("Taxes & Fees", "835252", "Expense", ["Income Tax", "VAT / Sales Tax", "Bank & Payment Fees"]),
    ("Debt", "7B4FBF", "Debt", ["Business Loan Payment", "Credit Line Payment", "Equipment Financing"]),
    ("Savings", "1E9E8A", "Savings", ["Tax Reserve", "Emergency Reserve", "Expansion Fund"]),
    ("Other", "6B7280", "Expense", ["Miscellaneous", "Owner Draw", "Charitable Donations"]),
]

# Small additions on top of the personal tree for shared households.
EXTRAS = {
    "couple": [("Entertainment", "Date Nights"), ("Other", "Shared Expenses")],
    "family": [("Education", "School Fees"), ("Family & Pets", "Kids' Allowance"), ("Food", "Family Meals"),
               ("Other", "Shared Expenses")],
}

KIND_LABEL = {"personal": "Just me", "couple": "Couple", "family": "Family", "business": "Business"}
KIND_BLURB = {
    "personal": "A private budget for one person.",
    "couple": "A shared budget for two people.",
    "family": "A shared budget for a household, with room for children and relatives.",
    "business": "Books for a small business and its team.",
}
KIND_DEFAULT_NAME = {"personal": "My budget", "couple": "Our budget", "family": "Family budget",
                     "business": "My business"}
# Most people a workspace of each kind can hold (owner included). Changing the kind checks the current count.
MAX_MEMBERS = {"personal": 1, "couple": 2, "family": 8, "business": 25}
# Role a new member gets when the invite does not say otherwise.
DEFAULT_INVITE_ROLE = {"personal": "viewer", "couple": "editor", "family": "editor", "business": "editor"}
CURRENCIES = ["Toman", "Rial", "USD", "EUR"]


def tree(kind: str):
    """The category tree for a workspace kind: [(category, color, type, [subs])] with the extras merged in."""
    base = BUSINESS if kind == "business" else PERSONAL
    out = [(c, col, t, list(subs)) for c, col, t, subs in base]
    for cat, sub in EXTRAS.get(kind, []):
        for row in out:
            if row[0] == cat and sub not in row[3]:
                row[3].append(sub)
    return out


def budget_rows(kind: str):
    """[(category, type)] in display order; the Debt row follows the debts' minimum payments."""
    return [(c, t) for c, _, t, _ in tree(kind)]
