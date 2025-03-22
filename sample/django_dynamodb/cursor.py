import re

class DatabaseCursor:
    def __init__(self, connection):
        self.connection = connection
        self.results = []
        self.index = 0

    def execute(self, query, params=None):
        if query.lower().startswith("select"):
            return self._handle_select(query, params)
        elif query.lower().startswith("insert"):
            return self._handle_insert(query, params)
        elif query.lower().startswith("update"):
            return self._handle_update(query, params)
        elif query.lower().startswith("delete"):
            return self._handle_delete(query, params)
        elif query.lower().startswith("create table"):
            return self._handle_create_table(query, params)
        else:
            raise NotImplementedError("DynamoDB doesn't support SQL directly.")

    def _handle_create_table(self, query, params=None):
        match = re.match(r"CREATE TABLE (\w+) \((.+)\)", query, re.IGNORECASE)
        if not match:
            raise ValueError("Invalid CREATE TABLE syntax.")

        table_name, columns_str = match.groups()

        columns = [col.strip() for col in columns_str.split(",")]

        key_schema = []
        attribute_definitions = []

        for col in columns:
            parts = col.split()
            col_name = parts[0]
            col_type = parts[1].upper()

            if "PRIMARY KEY" in col:
                key_schema.append({"AttributeName": col_name, "KeyType": "HASH"})

            if col_type in ["VARCHAR", "TEXT", "CHAR"]:
                attribute_definitions.append({"AttributeName": col_name, "AttributeType": "S"})
            elif col_type in ["INTEGER", "BIGINT", "SMALLINT"]:
                attribute_definitions.append({"AttributeName": col_name, "AttributeType": "N"})
            elif col_type in ["BLOB", "BYTEA"]:
                attribute_definitions.append({"AttributeName": col_name, "AttributeType": "B"})
            else:
                attribute_definitions.append({"AttributeName": col_name, "AttributeType": "S"})

        if not key_schema:
            raise ValueError("A PRIMARY KEY is required for DynamoDB tables.")

        try:
            self.connection.create_table(
                TableName=table_name,
                KeySchema=key_schema,
                AttributeDefinitions=attribute_definitions,
                ProvisionedThroughput={"ReadCapacityUnits": 5, "WriteCapacityUnits": 5},
            )
            print(f"Table '{table_name}' created successfully!")
        except self.connection.exceptions.ResourceInUseException:
            print(f"Table '{table_name}' already exists.")

    def _handle_select(self, query, params):
        table_name = self._extract_table_name(query)
        table = self.connection.Table(table_name)
        response = table.scan()
        self.results = response.get("Items", [])
        self.index = 0

    def _handle_insert(self, query, params):
        table_name = self._extract_table_name(query)
        table = self.connection.Table(table_name)
        item = self._extract_insert_values(query, params)
        table.put_item(Item=item)

    def _handle_update(self, query, params):
        raise NotImplementedError("UPDATE not implemented yet.")

    def _handle_delete(self, query, params):
        raise NotImplementedError("DELETE not implemented yet.")

    def _extract_table_name(self, query):
        query = query.lower()

        match = re.match(r"create table (\w+) \((.+)\)", query, re.IGNORECASE)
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

    def _extract_insert_values(self, query, params):
        columns_start = query.index("(") + 1
        columns_end = query.index(")")
        columns = query[columns_start:columns_end].replace(" ", "").split(",")

        values_start = query.rindex("(") + 1
        values_end = query.rindex(")")
        values = params if params else query[values_start:values_end].split(",")

        return dict(zip(columns, values))

    def fetchone(self):
        if self.index < len(self.results):
            result = self.results[self.index]
            self.index += 1
            return result
        return None

    def fetchall(self):
        result = self.results[self.index :]
        self.index = len(self.results)
        return result

    def close(self):
        self.results = []
        self.index = 0
