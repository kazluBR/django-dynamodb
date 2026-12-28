import re
import uuid
import botocore.exceptions
from boto3.dynamodb.conditions import Attr
from django.conf import settings

class DatabaseCursor:
    def __init__(self, connection):
        self.connection = connection
        self.results = []
        self.index = 0
        self.description = None
        self.rowcount = -1

    def execute(self, query, params=None):
        query_lower = query.lower()

        if query_lower.startswith("select"):
            return self._handle_select(query, params)
        elif query_lower.startswith("insert"):
            return self._handle_insert(query, params)
        elif query_lower.startswith("update"):
            return self._handle_update(query, params)
        elif query_lower.startswith("delete"):
            return self._handle_delete(query, params)
        elif query_lower.startswith("create table"):
            return self._handle_create_table(query, params)
        elif query_lower.startswith("alter table"):
            return None
        elif query_lower.startswith("alter column"):
            return None
        elif query_lower.startswith("create index"):
            return None
        else:
            raise NotImplementedError("DynamoDB doesn't support SQL directly.")

    def _handle_create_table(self, query, params=None):
        table_name = self._extract_table_name(query)
        already_exists = table_name in self.connection.meta.client.list_tables()["TableNames"]

        if not already_exists:
            try:
                self.connection.meta.client.create_table(
                    TableName=table_name,
                    KeySchema=[{"AttributeName": "pk", "KeyType": "HASH"}],
                    AttributeDefinitions=[
                        {"AttributeName": "pk", "AttributeType": "S"},
                        {"AttributeName": "id", "AttributeType": "N"}
                    ],
                    BillingMode="PAY_PER_REQUEST",
                    GlobalSecondaryIndexes=[
                        {
                            "IndexName": "id-index",
                            "KeySchema": [
                                {"AttributeName": "id", "KeyType": "HASH"}
                            ],
                            "Projection": {"ProjectionType": "ALL"},
                        }
                    ]
                )

                waiter = self.connection.meta.client.get_waiter('table_exists')
                waiter.wait(TableName=table_name)
            except botocore.exceptions.ClientError as e:
                raise

    def _handle_select(self, query, params):
        table_name = self._extract_table_name(query)
        table = self.connection.Table(table_name)

        where_clause_match = re.search(r"WHERE\s+(.+?)\s+LIMIT", query, re.IGNORECASE)
        
        filter_expression = None
        if where_clause_match and params:
            where_clause = where_clause_match.group(1)
            conditions = where_clause.split("AND")
            
            filter_conditions = []
            for i, condition in enumerate(conditions):
                match = re.search(r"(\w+\.\w+)\s*=\s*%s", condition.strip())
                if match:
                    field = match.group(1).split(".")[-1]
                    value = params[i]
                    filter_conditions.append(Attr(field).eq(value))

            if filter_conditions:
                filter_expression = filter_conditions[0]
                for expr in filter_conditions[1:]:
                    filter_expression &= expr

        response = table.scan(FilterExpression=filter_expression) if filter_expression else table.scan()
        items = response.get("Items", [])

        if not items:
            self.results = []
            self.index = 0
            return

        column_order = ["id"] + [key for key in items[0].keys() if key != "id"]
        self.results = [tuple(item.get(col, None) for col in column_order) for item in items]

        self.index = 0

    def _extract_insert_details(self, query):
        query = query.lower().strip()

        match = re.match(r"^insert into (\w+)\s*\((.*?)\)", query, re.IGNORECASE)
        
        if match:
            columns = [col.strip() for col in match.group(2).split(",")]
            return columns

        return []

    def _get_next_id(self, table):
        try:
            response = table.scan(ProjectionExpression="id")

            ids = [item["id"] for item in response.get("Items", [])]
            last_id = max(ids) if ids else 0
        
        except botocore.exceptions.ClientError as e:
            last_id = 0

        return last_id + 1
    
    def _handle_insert(self, query, params):
        table_name = self._extract_table_name(query)
        table = self.connection.Table(table_name)

        columns  = self._extract_insert_details(query)
        if columns and params:
            item = {column: value for column, value in zip(columns, params)}
        item["pk"] = str(uuid.uuid4())
        item["id"] = self._get_next_id(table)

        table.put_item(Item=item)

    def _handle_update(self, query, params):
        raise NotImplementedError("UPDATE not implemented yet.")

    def _handle_delete(self, query, params):
        raise NotImplementedError("DELETE not implemented yet.")

    def _extract_table_name(self, query):
        query = query.lower()

        prefix = settings.DATABASES["default"].get("PREFIX_NAME", '')
        table_name = ""
        
        match = re.search(r"create table (\w+)", query, re.IGNORECASE)
        if match:
            table_name = match.group(1)
            return f"{prefix}_{table_name}"
        
        match = re.search(r"from\s+([a-zA-Z0-9_]+)", query)
        if match:
            table_name = match.group(1)
            return f"{prefix}_{table_name}"

        match = re.search(r"insert\s+into\s+([a-zA-Z0-9_]+)", query)
        if match:
            table_name = match.group(1)
            return f"{prefix}_{table_name}"

        match = re.search(r"update\s+([a-zA-Z0-9_]+)", query)
        if match:
            table_name = match.group(1)
            return f"{prefix}_{table_name}"

        match = re.search(r"delete\s+from\s+([a-zA-Z0-9_]+)", query)
        if match:
            table_name = match.group(1)
            return f"{prefix}_{table_name}"

        raise ValueError(f"Unable to determine table name in query: {query}")

    def fetchone(self):
        if self.index < len(self.results):
            result_dict = self.results[self.index]
            self.index += 1
            return tuple(result_dict[col] for col in self.columns)
        return None

    def fetchall(self):
        result = [
            tuple(item[col] for col in self.columns) for item in self.results[self.index:]
        ]
        self.index = len(self.results)
        return result
    
    def fetchmany(self, size=1):
        result = self.results[self.index : self.index + size]
        self.index += len(result)
        return result

    def close(self):
        self.results = []
        self.index = 0
        self.description = None
        self.rowcount = -1
