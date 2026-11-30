"""WEBSITE LEAD HUNTER — autonomous outreach worker.

Pipeline:  find -> qualify -> dedupe -> CRM -> generate short message -> send-queue -> send -> dashboard

Safety: dry_run by default; WhatsApp cold first-contact is refused (Meta policy).
"""
__version__ = "0.1.0"
