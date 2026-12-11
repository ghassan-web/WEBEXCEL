"""Quote PostgreSQL identifiers embedded in SQLAlchemy text(), without DBAPI escaping.

SQLAlchemy's text compiler performs percent escaping for psycopg2. Using the
psycopg2 dialect preparer first would escape percent signs twice.
"""


class TextIdentifierPreparer:
    @staticmethod
    def quote(identifier):
        if not isinstance(identifier, str) or "\x00" in identifier:
            raise ValueError("SQL identifier must be a string without NUL characters")
        return '"' + identifier.replace('"', '""') + '"'

    quote_schema = quote


def text_identifier_preparer(db=None):
    return TextIdentifierPreparer()
