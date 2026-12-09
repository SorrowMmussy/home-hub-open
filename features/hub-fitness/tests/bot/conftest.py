"""Bot fixtures: a migrated temp database, a fake Telegram and a fake clock."""

import pytest
from sqlalchemy.orm import Session, sessionmaker

from tests.bot.fake import Harness, make_harness


@pytest.fixture
def h(factory: sessionmaker[Session]) -> Harness:
    return make_harness(factory)
