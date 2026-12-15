from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.repositories.health import ping_database


def database_is_ready(session: Session) -> bool:
    try:
        ping_database(session)
    except SQLAlchemyError:
        return False
    return True
