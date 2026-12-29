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
backend with stock ORM and integrity checks on.

| Scenario | django-dynamodb | integrity off | PynamoDB | PostgreSQL |
| --- | --- | --- | --- | --- |
| Catalog | 286 | 232 | 140 | 4.6 |
| Search | 403 | 308 | 93 | 1.8 |
| Category filter | 900 | 700 | 198 | 1.8 |
| Author filter | 346 | 263 | 90 | 1.3 |
| Book detail | 204 | 155 | 88 | 0.7 |
| My orders | 1714 | 1659 | 1358 | 10.0 |
| Create order | 217 | 232 | 237 | 15.0 |
| Create book | 682 | 694 | 150 | 27.6 |

Integrity checks act on writes only. Turning
fk_integrity_check off does not change latency
structurally, read differences are round trip drift; the
real effect is write cost, creating an order drops from
14 to 10 WRU and creating a book from 17 to 11 WRU.

Raw latency is not the argument. Against idiomatic
PynamoDB the direct layer wins latency and cost; against
PostgreSQL the worsening is large, even allowing for round
trip time. What this backend buys is the stock Django
ecosystem, Admin, auth, sessions and migrations, on
DynamoDB with near zero idle cost, against an RDS floor
around US$ 14 per month idle. The niche is existing Django
leaving relational at moderate, irregular traffic for
operations and idle cost. Latency critical or high constant
traffic should stay relational or go access-pattern
PynamoDB.
