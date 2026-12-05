"""Email through Microsoft 365 / Outlook (Microsoft Graph), Phase A.

graph.py    the real client (create draft, send it, read ONLY the configured folder)
fake.py     an in-memory mailbox for tests and offline work (never uses a network)
links.py    signed click / open / unsubscribe links, the lead's reference code
render.py   template -> subject, HTML and text (button, unsubscribe footer)
mailbox.py  reading mailbox messages: reference code, bounce detection, quoted text
"""
