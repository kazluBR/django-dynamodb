# Comparison

Other approaches run Django on DynamoDB by replacing layers above
the database: custom models, custom auth, custom sessions, or a
PynamoDB model layer beside the ORM. The jpwhite3
django-dynamodb-backend project takes that route.

This project takes the opposite route: only the ENGINE changes.
Models, migrations, auth, sessions, Admin and contrib apps stay
stock Django, proven by running the unmodified contrib flow and
Admin on DynamoDB and by the official Django test suite matrix.

The trade-off is declared emulation: queries without an index
Scan with a warning, aggregation is in memory with a cap, and
transactions obey the DynamoDB 100 item limit. A measured
performance comparison with the same bookstore domain represented
in both designs, same load on real AWS, is tracked separately and
will be published with methodology and fairness caveats, because
the designs replace different layers and not every scenario is
equivalent.
