"""The Fitness group bot.

The pure parts (no database, clock, network or Telegram types): ``grammar`` (message
text to log items), ``aliases`` (exercise words to catalog ids, data in ``data/aliases.json``)
and ``render`` (HTML-escaped reply text). The process: ``telegram`` (the only module
that talks to the network), ``runner`` (the loop), ``router`` (the gate), ``context``,
``limits``, ``texts`` and ``handlers``. The web app never imports this package's process parts.
"""
