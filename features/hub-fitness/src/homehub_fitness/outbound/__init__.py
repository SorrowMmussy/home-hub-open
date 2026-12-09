"""Outbound network code of the bot process: one module per service, each
behind its own switch in ``config.py``, each off by default.

Only the bot process imports this package. ``services/``, ``api/`` and ``engine/`` import
nothing from it (a test checks), so the web API stays offline. ``linkcheck`` is
the weekly YouTube link check, ``mail`` SMTP (the only importer of ``smtplib``),
``mail_render`` pure, ``garmin_personal`` the Garmin pull (the owner's own Garmin Personal API key).
"""
