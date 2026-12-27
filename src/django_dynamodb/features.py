from django.db.backends.base.features import BaseDatabaseFeatures


class DatabaseFeatures(BaseDatabaseFeatures):
    """Honest feature declarations (Task 1.2 audit).

    Every flag inherited as True from BaseDatabaseFeatures was
    checked against what the compiler actually implements.
    Anything not implemented is declared False so Django refuses
    or avoids the path instead of the backend silently
    misbehaving. A flag flips to True only in the pull request
    that implements and tests the behavior.
    """

    # Transactions: no multi-item atomicity yet (Phase 3).
    supports_transactions = True
    atomic_transactions = False
    uses_savepoints = True
    can_defer_constraint_checks = False

    # Query shapes the compiler refuses today.
    supports_subqueries = False
    supports_select_union = False
    supports_select_intersection = False
    supports_select_difference = False
    supports_tuple_lookups = False
    supports_tuple_comparison_against_subquery = False
    allow_sliced_subqueries_with_in = False
    supports_aggregate_distinct_multiple_argument = False
    supports_bit_aggregations = False
    supports_default_in_bit_aggregations = False
    supports_regex_backreferencing = False
    supports_date_lookup_using_string = False

    # Indexes and constraints DynamoDB does not have.
    supports_partial_indexes = False
    supports_functions_in_partial_indexes = False
    supports_expression_indexes = False
    supports_index_column_ordering = False
    supports_column_check_constraints = False
    supports_table_check_constraints = False
    can_introspect_check_constraints = False
    supports_foreign_keys = False
    can_create_inline_fk = False
    indexes_foreign_keys = False
    supports_on_delete_db_cascade = False
    supports_on_delete_db_default = False
    supports_on_delete_db_null = False

    # Types and expressions.
    supports_json_field = False
    can_introspect_json_field = False
    supports_primitives_in_json_field = False
    supports_json_field_contains = False
    has_json_object_function = False
    supports_json_negative_indexing = False
    supports_expression_defaults = False
    supports_default_keyword_in_insert = False
    supports_default_keyword_in_bulk_insert = False
    supports_boolean_expr_in_select_clause = False
    supports_comparing_boolean_expr = False
    supports_cast_with_precision = False
    supports_collation_on_charfield = False
    supports_collation_on_textfield = False
    supports_non_deterministic_collations = False
    supports_default_in_lead_lag = False
    supports_timezones = False
    has_zoneinfo_database = False
    supports_order_by_nulls_modifier = False

    # Writes.
    has_bulk_insert = True
    can_return_rows_from_bulk_insert = True
    supports_ignore_conflicts = False
    can_return_columns_from_insert = True
    update_can_self_select = False
    delete_can_self_reference_subquery = False

    # Introspection and schema.
    can_introspect_autofield = True
    can_introspect_binary_field = False
    can_introspect_default = False
    can_introspect_foreign_keys = False
    supports_inspectdb = False
    supports_sequence_reset = False
    supports_forward_references = False
    allows_group_by_lob = False
    allows_group_by_select_index = False
    supports_subqueries_in_group_by = False
    ignores_unnecessary_order_by_in_subqueries = False
    has_select_for_update = False
    supports_select_for_update_with_limit = False
    supports_paramstyle_pyformat = False
