# AAKAVI ERP fix — count-wise electricity allocation

Problem (found 27 Dec 2026): Cost & Power per kg allocates power flat per autoconer kg. In a unit running multiple counts, 20s and 57s get the same units/kg and ₹/kg, distorting profit per count. AAKAVI has 3 own units with different count patterns/capacity varying by situation, 1 conversion unit, doubling job work outside.

## Required formula (per unit, per period)
Allocate the unit's total electricity units to counts by count-weighted production:

- Weight_i = Actual autoconer kg_i × Standard units/kg norm_i
  (until norms are set, use count number as the weight: Weight_i = kg_i × count_i)
- Allocated units_i = Total unit units × Weight_i ÷ Σ Weight
- Units/kg_i = Allocated units_i ÷ Actual kg_i
- Electricity ₹/kg_i = Units/kg_i × Power rate (₹/unit)

Target production is NOT used in allocation (actual kg only). Target is for efficiency variance reporting only.

## Worked example (Viknesh's figures, 27 Dec 2026)
Unit 3: 57s target 20,000 kg, achieved 15,000 kg; 20s target 40,000 kg, achieved 30,000 kg; total units consumed 1,20,000; rate ₹6/unit.

- Weights: 57s 15,000×57=8,55,000; 20s 30,000×20=6,00,000; total 14,55,000
- Allocated: 57s 70,515 units; 20s 49,485 units (sum = 1,20,000 ✓)
- 57s: 4.70 units/kg = ₹28.21/kg
- 20s: 1.65 units/kg = ₹9.90/kg
- Old flat method gave 2.67 units/kg = ₹16/kg for both — wrong.

## Implementation notes
1. Add "Standard units/kg norm" per count in Master (editable). Default weight = count if norm blank.
2. Apply allocation unit-wise first (Unit 1/2/3 electricity entered separately), then combine counts across units by kg-weighted average for overall profit per count. Also show unit-wise profit per count.
3. Double counts (2/20, 3/20 etc.): spinning power allocated on single count basis; doubling job-work charge added separately per received kg. Conversion job-work charges must also enter cost (currently missing).
4. Re-test with the worked example above: ERP must return 4.70 and 1.65 units/kg.
5. Related fixes from 27 Dec check: packing ₹80/kg formula to explain/validate; daily expenses into overhead or custom heads; wastage linked to pending; sales Paid/status from receipts; clear −14,000 kg double opening stock before 1 Jan go-live.
