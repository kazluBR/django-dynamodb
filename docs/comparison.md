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

## Measured numbers

Current state, bookstore domain, 200 books, median latency
in milliseconds, n=10, same load. Caveats: measured from a
VM outside AWS with variable round trip time, PostgreSQL
local without round trip, PynamoDB idiomatic with hand
designed GSIs and denormalization and no contrib apps, this
backend with stock ORM, integrity checks on and
ALL GSI projection.

| Scenario | django-dynamodb | PynamoDB | PostgreSQL |
| --- | --- | --- | --- |
| Catalog | 193 | 140 | 4.6 |
| Search | 236 | 93 | 1.8 |
| Category filter | 572 | 198 | 1.8 |
| Author filter | 140 | 90 | 1.3 |
| Book detail | 129 | 88 | 0.7 |
| My orders | 1077 | 1358 | 10.0 |
| Create order | 147 | 237 | 15.0 |
| Create book | 413 | 150 | 27.6 |

With ALL projection this backend is competitive with
idiomatic PynamoDB on common screens, ahead on my orders
and create order, and behind on category filter, search
and create book, where hand designed access patterns and
denormalization still win. Against PostgreSQL the latency
worsening is large, even allowing for round trip time. What this backend buys is the stock Django
ecosystem, Admin, auth, sessions and migrations, on
DynamoDB with near zero idle cost, against an RDS floor
around US$ 14 per month idle. The niche is existing Django
leaving relational at moderate, irregular traffic for
operations and idle cost. Latency critical or high constant
traffic should stay relational or go access-pattern
PynamoDB.
