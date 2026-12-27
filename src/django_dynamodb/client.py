class DatabaseClient:
    def __init__(self, connection):
        self.connection = connection

    def execute(self, query, params=None):
        raise NotImplementedError("DynamoDB doesn't support SQL directly.")