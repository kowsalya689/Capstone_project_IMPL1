# Data quality report
as_of=2026-11-20

## Tables
- production_records: 276 rows, 0 missing cells
- quality_inspections: 74 rows, 1 missing cells
- cutting_operations: 146 rows, 0 missing cells
- sewing_line_output: 138 rows, 0 missing cells
- inventory_transactions: 200 rows, 0 missing cells
- machine_maintenance: 40 rows, 4 missing cells
- customer_orders: 30 rows, 0 missing cells
- supplier_records: 10 rows, 0 missing cells
- employee_roles: 6 rows, 0 missing cells

## Errors
none

## Warnings / intentional edge cases
maintenance: RESOLVED ticket with missing resolved_at (intentional edge case)
quality: missing defect_type (intentional edge case)