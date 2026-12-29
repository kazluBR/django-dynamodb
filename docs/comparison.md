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

Bookstore domain, 200 books, real AWS staging, median latency.
Round trip time was lower on the remeasurement day, so part of
the general improvement is network; structural gains are
category filter, my orders and writes.

| Scenario | Before | After 7.2 |
| --- | --- | --- |
| Catalog | 488 ms | 326 ms |
| Search | 897 ms | 440 ms |
| Category filter | 1868 ms | 1168 ms |
| Author filter | 605 ms | 403 ms |
| Book detail | 457 ms | 230 ms |
| My orders | 8291 ms | 3103 ms |
| Create order | 796 ms | 245 ms |
| Create book | 2187 ms | 730 ms |

With fk_integrity_check disabled, latency is similar and write
capacity drops, 14 to 10 WRU creating an order and 17 to 11
creating a book. The fast mode saves write cost; it does not
change the latency order of magnitude. Against idiomatic
PynamoDB with hand designed GSIs and denormalized author, the
direct layer still wins raw latency and cost; what this backend
buys is the stock Django ecosystem, Admin, auth, sessions and
migrations, on DynamoDB.

Final round after 7.3, clean base, integrity on, n=10.
Round trip time varies between measurement days, so read
these as same-day numbers with that caveat: catalog 235 ms,
search 300, category filter 681, author filter 264, book
detail 141, my orders 1679, create order 272, create book
821. Against the idiomatic PynamoDB reference, my orders
1679 vs 1358 ms and category 681 vs 198 ms: the gap closed
a lot on my orders, category remains the farthest scenario.
