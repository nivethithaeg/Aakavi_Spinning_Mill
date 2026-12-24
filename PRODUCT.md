# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users
Everyone in AAKAVI Spinning Mills uses it about equally (confirmed): office and accounts staff entering expenses, sales, purchases and payments; the owner / director checking the dashboard, reports and approvals; and supervisors on the mill floor entering production and wastage. Use is split between office PCs/laptops and mobile phones (confirmed). Staff are Tamil speakers; the interface copy is English.

## Product Purpose
A web ERP for the three AAKAVI spinning mill units (Unit 1, 2, 3). It records daily production and wastage, sales, purchases, stock transfers, doubling and conversion job-work, daily expenses, receivables/payables and payments, and turns them into a dashboard, alerts and exportable reports (Excel, PDF, CSV, print). Success: entries are fast and error-free, and the owner can see the mill's state at a glance.

## Positioning
Built around this mill's own workflow and terms (counts like 2/40, bales, cones, cone covers, sacks, doubling and conversion parties, wastage norms per process) rather than a generic accounting package.

## Operating Context
- Daily data entry through list pages (filters + table + New) and document forms (draft, submit, approve, post).
- Documents carry approval states: Draft, Submitted, Approved, Posted, Cancelled, Reversed; expenses also carry payment status Paid / Unpaid / Cheque.
- Reports and lists are exported and printed; printing must stay legible.
- Role-based access: owner, admin, unit managers, accounts, stores, production supervisor, HR, lab.
- Server-rendered Django templates with Bootstrap 5 and a small vanilla JS file (erp.js) for charts, alerts and add-on-the-fly selects.

## Capabilities and Constraints
- UI work must not change any functionality: same URLs, forms, field names, IDs, JS hooks, and test expectations (Django test suite in core/tests.py checks some markup, e.g. dashboard tile/card links).
- Some modules are switched off and show "not set up yet" pages (Quality, Maintenance, HR, Reports index for now).
- Dense data tables with many columns (up to ~12) must stay readable on desktop and scroll on phones.

## Brand Commitments
- Name: AAKAVI Spinning Mills. Logo: lowercase "aakavi" wordmark in two blues, #1890b8 and #50c0e0 (static/img/logo.png, source C:\Users\dhars\Downloads\logo.png).
- User-pinned: bright and colorful UI, not only the logo blue; light and dark mode; data tables without rounded corners.

## Evidence on Hand
- Logo PNG (wordmark only, transparent background).
- Sample dashboard reference the user supplied: C:\Users\dhars\Downloads\AAKAVI ERP Dashboard.html.
- Local sample data in db.sqlite3 is synthetic, for viewing only.

## Product Principles
- Entry speed first: the most frequent tasks (new entry, filter, find a record) are always one obvious step away.
- Numbers must be scannable: amounts, kgs and counts line up and read at a glance.
- Status is never colour alone: every state shows a label and an icon.
- Works the same on a phone on the mill floor and a PC in the office.

## Accessibility & Inclusion
Text contrast at WCAG AA in both light and dark mode; touch targets usable on phones.
