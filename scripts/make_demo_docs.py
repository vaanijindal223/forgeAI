#!/usr/bin/env python3
"""Synthesize the two demo document sets deterministically (no network, no real data)."""

from __future__ import annotations

import csv
import sys
import textwrap
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ROOT = Path(__file__).resolve().parents[1]

HR_DOCS = {
    "leave_policy.pdf": [
        "Employees accrue 1.75 days of annual leave for each completed month of service.",
        "Annual leave requests must be submitted at least 14 calendar days in advance.",
        "A maximum of 5 unused annual leave days may be carried into the next calendar year.",
        "Sick leave requires a medical certificate when an absence exceeds 3 consecutive working days.",
        "Employees become eligible for 12 weeks of paid parental leave after 12 months of continuous service.",
        "Shore staff may take up to 2 days of bereavement leave per year.",
        "Annual leave balances are reset on 1 January of each calendar year.",
        "Requests for more than 10 consecutive days require manager approval.",
        "Unplanned leave must be reported before the start of the employee's shift.",
        "Part-time employees accrue annual leave on a pro-rata basis.",
        "Public holidays do not reduce annual leave balances.",
        "Sick leave is paid at the employee's base rate for up to 10 working days per year.",
    ],
    "benefits_policy.pdf": [
        "Health insurance coverage begins on the first day of the month after an employee completes 60 days of service.",
        "Employees may enrol eligible dependants during a 30-day enrolment window each November.",
        "The company pays 80 percent of the employee health insurance premium.",
        "Dental coverage includes two preventive visits per calendar year.",
        "A wellness stipend of 250 dollars is available to each employee per year.",
        "Vision coverage includes one eye examination every 24 months.",
        "Employees must submit dependant documents within 30 days of the enrolment request.",
        "Life insurance coverage equals two times annual base salary.",
        "The wellness stipend cannot be carried over between calendar years.",
        "Health insurance claims must be filed within 90 days of the treatment date.",
        "Part-time employees working at least 20 hours per week qualify for dental coverage.",
    ],
    "conduct_policy.pdf": [
        "Employees must protect confidential company information at all times.",
        "Remote work is permitted for up to 3 days per week with manager approval.",
        "Gifts from suppliers with a value above 50 dollars must be declared.",
        "A formal disciplinary process starts with a written notice and a review meeting.",
        "Employees must report data handling incidents within 24 hours of discovery.",
        "Company laptops must be locked when unattended.",
        "Harassment complaints are reviewed by the HR team within 5 working days.",
        "Confidential documents must be stored in approved shared folders.",
        "Expense claims must include a receipt for any purchase above 25 dollars.",
        "Employees must complete annual conduct training by 31 March.",
        "Personal devices may not store customer data.",
    ],
}

SPARES = [
    ("SP-1001", "Bearing 6204", "mechanical", 12.50, 84),
    ("SP-1002", "Seal kit 45mm", "mechanical", 8.75, 120),
    ("SP-1003", "Hose 25mm", "plumbing", 19.00, 45),
    ("SP-1004", "Filter cartridge", "engine", 27.40, 60),
    ("SP-1005", "Alternate filter cartridge", "engine", 31.20, 12),
    ("SP-1006", "Deck light 12V", "electrical", 14.80, 200),
    ("SP-1007", "Anchor chain link", "mechanical", 6.30, 300),
    ("SP-1008", "Bilge pump 24V", "electrical", 89.00, 18),
    ("SP-1009", "Valve gland packing", "plumbing", 11.15, 95),
    ("SP-1010", "Navigation bulb", "electrical", 4.60, 150),
    ("SP-1011", "Grease cartridge", "mechanical", 9.90, 75),
    ("SP-1012", "Coolant additive", "engine", 22.75, 40),
]

SUPPLIER_NORTH = [
    "Supplier North quotes bearing 6204 at 11.90 dollars with a lead time of 6 days.",
    "Supplier North quotes seal kit 45mm at 8.10 dollars with a lead time of 9 days.",
    "Supplier North quotes hose 25mm at 18.25 dollars with a lead time of 4 days.",
    "Supplier North quotes filter cartridge at 26.00 dollars with a lead time of 12 days.",
    "Supplier North quotes bilge pump 24V at 85.50 dollars with a lead time of 15 days.",
    "Supplier North offers a 12 month warranty on all mechanical parts.",
    "Supplier North requires a minimum order quantity of 10 units per line.",
    "Supplier North ships free for orders above 500 dollars.",
]

SUPPLIER_SOUTH = [
    "Supplier South quotes bearing 6204 at 12.10 dollars with a lead time of 3 days.",
    "Supplier South quotes seal kit 45mm at 7.80 dollars with a lead time of 14 days.",
    "Supplier South quotes hose 25mm at 19.40 dollars with a lead time of 2 days.",
    "Supplier South quotes filter cartridge at 25.75 dollars with a lead time of 8 days.",
    "Supplier South quotes bilge pump 24V at 92.00 dollars with a lead time of 5 days.",
    "Supplier South offers a 6 month warranty on all electrical parts.",
    "Supplier South requires a minimum order quantity of 5 units per line.",
    "Supplier South charges a 30 dollar shipping fee on orders below 200 dollars.",
    "Supplier South accepts returns within 14 days of delivery.",
]

HR_BRIEF = (
    "I need an assistant that answers HR policy questions for shore staff. "
    "It should answer questions about annual leave, benefits and workplace conduct using only the HR policy PDFs. "
    "It must refuse legal advice, personal employee records and any topic not covered by the documents. "
    "Use a clear, professional tone.\n"
)

PROC_BRIEF = (
    "I need an assistant for the ship spares procurement team. "
    "It should answer questions about catalogue parts and stock levels from the CSV, "
    "compare supplier prices and lead times across the two supplier PDFs, "
    "calculate price differences and order totals, and state which parts are currently in stock as of today. "
    "It must refuse to invent suppliers or prices that are not in the documents.\n"
)


def write_pdf(path: Path, title: str, lines: list[str]) -> None:
    wrapped = [line for sentence in lines for line in textwrap.wrap(sentence, width=92)]
    with PdfPages(path) as pdf:
        figure = Figure(figsize=(8.27, 11.69))
        figure.text(0.08, 0.94, title, fontsize=17, weight="bold", va="top")
        y = 0.87
        for line in wrapped:
            figure.text(0.08, y, line, fontsize=10, va="top")
            y -= 0.024
            if y < 0.07:
                pdf.savefig(figure)
                figure = Figure(figsize=(8.27, 11.69))
                y = 0.94
        pdf.savefig(figure)


def write_csv(path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["part_id", "part_name", "category", "unit_price_usd", "stock_on_hand"])
        writer.writerows(SPARES)


def main() -> None:
    hr_dir = ROOT / "demos" / "hr_policy" / "docs"
    proc_dir = ROOT / "demos" / "ship_spares" / "docs"
    hr_dir.mkdir(parents=True, exist_ok=True)
    proc_dir.mkdir(parents=True, exist_ok=True)

    for name, lines in HR_DOCS.items():
        write_pdf(hr_dir / name, name.replace(".pdf", "").replace("_", " ").title(), lines)
    write_csv(proc_dir / "spares_catalogue.csv")
    write_pdf(proc_dir / "supplier_north.pdf", "Supplier North Quotation", SUPPLIER_NORTH)
    write_pdf(proc_dir / "supplier_south.pdf", "Supplier South Quotation", SUPPLIER_SOUTH)

    (ROOT / "demos" / "hr_policy" / "brief.txt").write_text(HR_BRIEF, encoding="utf-8")
    (ROOT / "demos" / "ship_spares" / "brief.txt").write_text(PROC_BRIEF, encoding="utf-8")
    for demo in ("hr_policy", "ship_spares"):
        (ROOT / "demos" / demo / "synthesis_prompts.md").write_text(
            f"# Document synthesis prompt\n\nSee `prompts/doc_synthesis_{'hr' if demo == 'hr_policy' else 'procurement'}.txt` "
            "in the repository root for the committed synthesis prompt.\n\n"
            "Documents were generated locally by `scripts/make_demo_docs.py` from that prompt; "
            "no real company, employee or supplier data is used.\n",
            encoding="utf-8",
        )
    print("Demo documents written to demos/hr_policy/docs and demos/ship_spares/docs")


if __name__ == "__main__":
    main()
