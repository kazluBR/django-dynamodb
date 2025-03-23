import re
import uuid
import botocore.exceptions

class DatabaseCursor:
    def __init__(self, connection):
        self.connection = connection
        self.results = []
        self.index = 0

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

        try:
            self.connection.meta.client.create_table(
                TableName=table_name,
                KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
                AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}],
                BillingMode="PAY_PER_REQUEST",
            )
            print(f"Table {table_name} created successfully.")
        except botocore.exceptions.ClientError as e:
            if e.response["Error"]["Code"] == "ResourceInUseException":
                print(f"Table {table_name} already exists. Skipping creation.")
            else:
                raise

    def _handle_select(self, query, params):
        table_name = self._extract_table_name(query)
        table = self.connection.Table(table_name)
        
        response = table.scan()
        items = response.get("Items", [])

        if not items:
            self.results = []
            self.index = 0
            return

        column_order = list(items[0].keys())
        self.results = [tuple(item[col] for col in column_order) for item in items]

        self.index = 0

    def _extract_insert_details(self, query):
        query = query.lower().strip()

        match = re.match(r"^insert into (\w+)\s*\((.*?)\)", query, re.IGNORECASE)
        
        if match:
            columns = [col.strip() for col in match.group(2).split(",")]
            return columns

        return []

    def _handle_insert(self, query, params):
        table_name = self._extract_table_name(query)
        columns  = self._extract_insert_details(query)
        if columns and params:
            item = {column: value for column, value in zip(columns, params)}

        if "id" not in item:
            item["id"] = str(uuid.uuid4())

        table = self.connection.Table(table_name)
        table.put_item(Item=item)

    def _handle_update(self, query, params):
        raise NotImplementedError("UPDATE not implemented yet.")

    def _handle_delete(self, query, params):
        raise NotImplementedError("DELETE not implemented yet.")

    def _extract_table_name(self, query):
        query = query.lower()

        match = re.match(r"^create table (\w+)\s*\(\s*\)$", query, re.IGNORECASE)
        if match:
            return match.group(1)
    
        match = re.search(r"from\s+([a-zA-Z0-9_]+)", query)
        if match:
            return match.group(1)

        match = re.search(r"insert\s+into\s+([a-zA-Z0-9_]+)", query)
        if match:
            return match.group(1)

        match = re.search(r"update\s+([a-zA-Z0-9_]+)", query)
        if match:
            return match.group(1)

        match = re.search(r"delete\s+from\s+([a-zA-Z0-9_]+)", query)
        if match:
            return match.group(1)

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
