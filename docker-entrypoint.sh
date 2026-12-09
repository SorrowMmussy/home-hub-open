#!/bin/sh
# Container entrypoint: make sure the database schema is current, then run the server.
set -e
homehub migrate
exec homehub "$@"
