REQUIRED_CONFIG_KEYS = [
    'company_id',
    'sender_id',
    'sender_password',
    'user_id',
    'user_password',
]

KEY_PROPERTIES = {
    'accounts_payable_bills': ["RECORDNO"],
    'accounts_payable_bill_items': ["RECORDNO"],
    'accounts_payable_payments': ["RECORDNO"],
    'accounts_payable_payment_details': ["RECORDNO"],
    'accounts_payable_vendors': ["VENDORID"],
    "accounts_payable_adjustments": ["RECORDNO"],
    "accounts_payable_adjustment_items": ["RECORDNO"],
    "accounts_payable_bank_accounts": ["RECORDNO"],
    "checking_accounts": ["RECORDNO"],
    "savings_accounts": ["RECORDNO"],
    "card_accounts": ["RECORDNO"],
    "classes": ["RECORDNO"],
    "tasks": ["RECORDNO"],
    'general_ledger_accounts': ['RECORDNO'],
    'general_ledger_details': ["RECORDNO"],
    'general_ledger_journal_entries': ["RECORDNO"],
    'general_ledger_journal_entry_lines': ["RECORDNO"],
    "general_ledger_journals": ["RECORDNO"],
    "reporting_periods": ["RECORDNO"],
    "close_books": ["RECORDNO"],
    'projects': ["RECORDNO"],
    'invoices': ["RECORDNO"],
    'adjustments': ["RECORDNO"],
    'customers': ["RECORDNO"],
    'deposits': ["RECORDNO"],
    'items': ["RECORDNO"],
    'invoice_items': ["RECORDNO"],
    'adjustment_items': ["RECORDNO"],
    'departments': ["DEPARTMENTID"],
    'audit_history': ["ID"],
    'locations': ["RECORDNO"],
    'budget_details': ["RECORDNO"],
    'budget_list': ["RECORDNO"],
    'po_documents': ["RECORDNO"],
    'employees': ["RECORDNO"],
    'subsidiaries': ["RECORDNO"],
    "dimensions": ["objectName"],
    "dimension_values": ["id", "dimensionType"],
    'warehouses': ["RECORDNO"],
    'contracts': ["RECORDNO"],
    'cost_types': ["RECORDNO"],
    'affiliate_entities': ["RECORDNO"],
    'work_orders': ["RECORDNO"],
    'fixed_assets': ["RECORDNO"],
    'consolidation_books': ["RECORDNO"],
    'consolidation_book_journals': ["RECORDNO"],
}

# List of available objects with their internal object-reference/endpoint name.
INTACCT_OBJECTS = {
    "accounts_payable_bills": "APBILL",
    "accounts_payable_bill_items": "APBILLITEM",
    "accounts_payable_payments": "APPYMT",
    "accounts_payable_payment_details": "APPYMTDETAIL",
    "accounts_payable_vendors": "VENDOR",
    "accounts_payable_adjustments": "APADJUSTMENT",
    "accounts_payable_adjustment_items": "APADJUSTMENTITEM",
    "accounts_payable_bank_accounts": "PROVIDERBANKACCOUNT",
    "checking_accounts": "CHECKINGACCOUNT",
    "savings_accounts": "SAVINGSACCOUNT",
    "card_accounts": "CREDITCARD",
    "classes": "CLASS",
    "tasks": "TASK",
    "general_ledger_accounts": "GLACCOUNT",
    "general_ledger_details": "GLDETAIL",
    "general_ledger_journal_entries": "GLBATCH",
    "general_ledger_journal_entry_lines": "GLENTRY",
    "general_ledger_journals": "GLJOURNAL",
    "reporting_periods": "REPORTINGPERIOD",
    "close_books": "CLOSEBOOKS",
    "projects": "PROJECT",
    "invoices": "ARINVOICE",
    "adjustments": "ARADJUSTMENT",
    "customers": "CUSTOMER",
    "deposits": "DEPOSIT",
    "items": "ITEM",
    "invoice_items": "ARINVOICEITEM",
    "adjustment_items": "ARADJUSTMENTITEM",
    "departments": "DEPARTMENT",
    "audit_history": "AUDITHISTORY",
    "locations": "LOCATION",
    "budget_list": "GLBUDGETHEADER",
    "budget_details": "GLBUDGETITEM",
    "po_documents": "PODOCUMENT",
    "employees": "EMPLOYEE",
    "subsidiaries": "LOCATIONENTITY",
    "warehouses": "WAREHOUSE",
    # "contracts": "CONTRACT", # Unable to fetch data from the API
    # "cost_types": "COSTTYPE", # Unable to fetch data from the API
    "affiliate_entities": "AFFILIATEENTITY",
    # "work_orders": "WORKORDER", # Unable to fetch data from the API
    "fixed_assets": "FIXEDASSET",
    "dimensions": None,
    "dimension_values": None,
    "consolidation_books": "GCBOOK",
    "consolidation_book_journals": "GCBOOKADJJOURNAL"
}

NON_AUDIT_HISTORY_OBJECTS = [
    "dimensions",
    "dimension_values",
    'general_ledger_journal_entry_lines',
    'accounts_payable_bill_items',
    'accounts_payable_adjustment_items',
    'accounts_payable_payment_details',
    'adjustments',
    'adjustment_items',
    'invoice_items',
    'consolidation_book_journals',
    'close_books',
]

REP_KEYS = {
    "audit_history" : "ACCESSTIME",
    "general_ledger_journal_entry_lines": "ENTRY_DATE",
    "budget_details": None,
    "dimensions": None,
    "close_books": None,
}

STREAMS_WITH_ATTACHMENTS = {
    "accounts_payable_bills": "bill_attachments"
}

IGNORE_FIELDS =["PASSWORD"]



GET_BY_DATE_FIELD = "WHENMODIFIED"

# Streams that, on full syncs, are chunked by an integer ID column instead of by date.
# GLDETAIL is a view with heavily clustered WHENMODIFIED values; request cost is driven by
# the number of matched rows, so we bound it with fixed-width key ranges (HGI-11784).
ID_CHUNK_KEYS = {
    "general_ledger_details": "GLENTRYKEY",
}
ID_CHUNKED_STREAMS = frozenset(ID_CHUNK_KEYS)
DEFAULT_ID_CHUNK_SIZE = 100_000
DEFAULT_ID_PAGE_SIZE = 2000
MAX_PAGE_SIZE = 2000  # Intacct query API maximum

DEFAULT_API_URL = 'https://api.intacct.com/ia/xml/xmlgw.phtml'
