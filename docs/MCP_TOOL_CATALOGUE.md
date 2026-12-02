# MCP tool catalogue (shared server, stdio, read-only)
Identity: client sets `MCP_AUTH_TOKEN` (HMAC-signed user id) in the server's environment; role is read from `employee_roles`.
The model cannot choose or change identity. Every tool: authorise -> validate args -> parameterised query -> audit.

| Tool | Args | Resource (RBAC) |
|---|---|---|
| get_production_summary | date, line_id? | production |
| get_quality_inspection | order_id?, date? | quality |
| get_inventory_balance | item_name | inventory |
| list_low_stock_items* | – | inventory |
| get_cutting_summary | order_id, date? | cutting |
| get_sewing_line_output | line_id, date? | sewing |
| list_open_maintenance | – | maintenance |
| get_line_maintenance* | line_id, date? | maintenance |
| get_order_status | order_id | orders |
| list_delayed_orders* | – | orders |
| get_supplier_status* | supplier_id? | suppliers |
| search_manufacturing_documents | query, department? | documents + chunk ACL in the Qdrant filter |

\* added beyond the 8 tools in the master prompt (needed for cross-department questions).
No SQL, shell, filesystem or write tools exist. Errors are structured: `access_denied`, `invalid_argument`, `internal_error`.
