"""Data-access layer for Caliber.

Import the module you need, for example:

    from caliber.Db import events
    events.list_events(conn, start_date, end_date)

Every function takes an open connection first, so the caller (a tool, a test, the
eval harness) controls the transaction. Failures raise the typed errors in errors.py.
"""
