from datetime import datetime

from sqlmodel import Session, select

from app.data.data import engine, EmailProgress

CURSOR_KEY = "main_cursor"


class StateManager():
    """
    Keeps the Gmail historyId cursor in the database, so it survives restarts/redeploys.
    Every notification is processed from the stored cursor up to now, then the cursor is moved forward.
    """

    @staticmethod
    def get_history_id() -> str | None:
        with Session(engine) as session:
            cursor = session.exec(select(EmailProgress).where(EmailProgress.key == CURSOR_KEY)).first()

        return cursor.history_id if cursor else None

    @staticmethod
    def set_history_id(history_id: str) -> None:
        with Session(engine) as session:
            cursor = session.exec(select(EmailProgress).where(EmailProgress.key == CURSOR_KEY)).first()

            if cursor is None:
                cursor = EmailProgress(key=CURSOR_KEY, history_id=str(history_id), updated_at=datetime.now())
            else:
                cursor.history_id = str(history_id)
                cursor.updated_at = datetime.now()

            session.add(cursor)
            session.commit()

    @staticmethod
    def init_history_id(history_id: str) -> None:
        """Sets the cursor only if there is none yet (first deploy / empty database)."""
        if StateManager.get_history_id() is None:
            StateManager.set_history_id(history_id)
